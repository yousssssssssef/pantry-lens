"""Reviewed, device-local products. The benchmark snapshot remains immutable."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from contextlib import closing
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from catalog import valid
from nutrients import NUTRIENTS
from retrieval import normalize


class Label(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True
    )
    barcode: str = Field(max_length=14)
    name: str = Field(min_length=1, max_length=120)
    brand: str = Field(default="", max_length=70)
    category: str = Field(default="uncategorized", max_length=60)
    aliases: list[str] = Field(default_factory=list, max_length=12)
    basis: Literal["100g", "100ml"]
    kcal: float | None = Field(None, ge=0, le=950)
    sugar: float | None = Field(None, ge=0, le=100)
    fat: float | None = Field(None, ge=0, le=100)
    protein: float | None = Field(None, ge=0, le=100)
    satfat: float | None = Field(None, ge=0, le=100)
    carbs: float | None = Field(None, ge=0, le=100)
    fiber: float | None = Field(None, ge=0, le=100)
    salt: float | None = Field(None, ge=0, le=100)
    quantity: str = Field(default="", max_length=40)
    ingredients: str = Field(default="", max_length=5000)
    allergens: list[str] = Field(default_factory=list, max_length=40)
    origin: Literal["manual", "label", "online"] = "manual"
    reviewed: bool

    @model_validator(mode="after")
    def check(self):
        if not self.reviewed:
            raise ValueError("Check each field against the package before saving.")
        if not valid(self.barcode):
            raise ValueError("Check the barcode length and check digit.")
        if not normalize(self.name):
            raise ValueError("Enter a product name containing letters or digits.")
        if any(not normalize(x) or len(x) > 100 for x in self.aliases + self.allergens):
            raise ValueError("Use short, nonempty aliases and allergens.")
        self.category = normalize(self.category) or "uncategorized"
        if all(getattr(self, k) is None for k in NUTRIENTS):
            raise ValueError(
                "Enter at least one nutrition value. Leave unknown fields blank."
            )
        s = (self.sugar or 0) + (self.protein or 0)
        f = self.fat or 0
        if (self.basis == "100g" and s + f > 101) or (
            self.kcal is not None and s * 4 + f * 9 > self.kcal * 1.15 + 5
        ):
            raise ValueError(
                "These values look inconsistent. Check the energy, units and serving column."
            )
        for part, whole, text in (
            (self.sugar, self.carbs, "Sugars cannot exceed carbohydrate."),
            (self.satfat, self.fat, "Saturated fat cannot exceed total fat."),
        ):
            if None not in (part, whole) and part > whole + 0.5:
                raise ValueError(text)
        return self


PHOTOS = ("front", "back", "panel")


class Conflict(Exception):
    pass


class Library:
    def __init__(self, path, base):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.base = base
        with closing(sqlite3.connect(self.path)) as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS products(gtin TEXT PRIMARY KEY, record TEXT NOT NULL)"
            )
            rows = self.read(con)
            if any(r["barcode"].zfill(14) in base.codes for r in rows):
                raise RuntimeError(
                    "Local barcode overlaps new snapshot. Resolve before changing the snapshot."
                )
            self.active = base.extend(rows)

    def read(self, db):
        rows = [
            json.loads(r[0])
            for r in db.execute("SELECT record FROM products ORDER BY rowid")
        ]
        for row in rows:
            public = self.base.store and self.base.store.lookup(row["barcode"])
            row["photos"] = dict(public["photos"]) if public else {}
            row["photos"].update(
                (k, "own") for k in PHOTOS if self.photo(row["barcode"], k).exists()
            )
        return rows

    def photo(self, code, kind):
        return self.path.parent / "photos" / f"{code.zfill(14)}-{kind}.jpg"

    def change(self, code, label=None, revision=None):
        """Caller serializes writes. Build a replacement index before committing."""
        key = code.zfill(14)
        if key in self.base.codes:
            raise Conflict("This barcode belongs to the reference catalog.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prev = db.execute(
                "SELECT record FROM products WHERE gtin=?", (key,)
            ).fetchone()
            old = json.loads(prev[0]) if prev else None
            if revision is None and old:
                raise Conflict(
                    "This barcode already exists. Open My products to edit it."
                )
            if revision is not None and (not old or old["revision"] != revision):
                raise Conflict(
                    "The record changed. Reopen My products to see the latest version."
                )
            item = None
            if label is None:
                if not old or not revision:
                    raise Conflict("A current revision is required.")
                db.execute("DELETE FROM products WHERE gtin=?", (key,))
            else:
                if code != label.barcode or (old and old["barcode"] != code):
                    raise Conflict("You cannot change the barcode of a saved product.")
                stamp = datetime.now(timezone.utc).isoformat()
                item = dict(
                    label.model_dump(),
                    id=code,
                    local=True,
                    basis_inferred=False,
                    source="https://world.openfoodfacts.org/product/" + code
                    if label.origin == "online"
                    else "",
                    revision=uuid4().hex,
                    updated=stamp,
                    created=old["created"] if old else stamp,
                )
                db.execute(
                    "INSERT INTO products VALUES(?,?) ON CONFLICT(gtin) DO UPDATE SET record=excluded.record",
                    (key, json.dumps(item, ensure_ascii=False)),
                )
            fresh = self.base.extend(self.read(db), self.active)
            for r in self.active.by_id.values():
                if r.get("live") and r["barcode"].zfill(14) not in fresh.codes:
                    fresh.by_id[r["id"]] = r
                    fresh.codes[r["barcode"].zfill(14)] = r
        if label is None:
            for kind in PHOTOS:
                self.photo(code, kind).unlink(missing_ok=True)
        self.active = fresh
        return item
