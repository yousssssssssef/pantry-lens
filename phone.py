"""Serve Pantry Lens to this Mac and, over HTTPS, to paired phones on the same network.

Both doors share one process, so a product saved on a phone is visible on the Mac at once.
The Mac door listens on loopback. The phone door listens on one private address and marks
each request as remote, and app.py refuses a remote request that has no session.
"""

import asyncio
import contextlib
import hashlib
import ipaddress
import os
import re
import signal
import ssl
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
OPENSSL = "/usr/bin/openssl"
# Apple rejects a server certificate that is valid for more than 825 days.
LEAF_DAYS, ROOT_DAYS = 390, 3650
PRIVATE = ("10.0.0.0/255.0.0.0", "172.16.0.0/255.240.0.0", "192.168.0.0/255.255.0.0")


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def usable(address):
    """Only home and office ranges. A public address would expose the app to the internet."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return any(ip in ipaddress.ip_network(net) for net in PRIVATE)


def lan_address():
    if chosen := os.getenv("PANTRY_LAN"):
        return chosen
    for name in run("/sbin/ifconfig", "-l").split():
        if name.startswith("en"):
            found = subprocess.run(
                ["/usr/sbin/ipconfig", "getifaddr", name], capture_output=True, text=True
            ).stdout.strip()
            if usable(found):
                return found
    return None


def host_name():
    name = run("/usr/sbin/scutil", "--get", "LocalHostName").lower()
    if not re.fullmatch(r"[a-z0-9-]{1,63}", name):
        raise RuntimeError("This Mac has no usable local network name.")
    return name + ".local"


def certificates(folder, host, address):
    """Create a private authority once, and a fresh server certificate when one is needed.

    The authority is constrained to this Mac's name and to private addresses. A phone that
    trusts it therefore does not trust it for any other website, even if the key is stolen.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    tag = hashlib.sha256(host.encode()).hexdigest()[:8]
    ca, ca_key = folder / f"ca-{tag}.crt", folder / f"ca-{tag}.key"
    leaf, leaf_key = folder / "server.crt", folder / "server.key"
    old = os.umask(0o077)
    try:
        if not (ca.exists() and ca_key.exists()):
            allowed = ",".join([f"permitted;DNS:{host}"] + [f"permitted;IP:{n}" for n in PRIVATE])
            config = folder / "ca.cnf"
            config.write_text(
                "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=v3\n"
                f"[dn]\nCN=Pantry Lens on {host}\n"
                "[v3]\nbasicConstraints=critical,CA:TRUE,pathlen:0\n"
                "keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n"
                f"nameConstraints=critical,{allowed}\n"
            )
            run(
                OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes",
                "-days", str(ROOT_DAYS), "-config", str(config),
                "-keyout", str(ca_key), "-out", str(ca),
            )  # fmt: skip
            leaf.unlink(missing_ok=True)
        wanted = folder / "server.txt"
        if not (leaf.exists() and leaf_key.exists() and fresh(wanted, f"{tag} {address}")):
            request, extra = folder / "server.csr", folder / "server.cnf"
            extra.write_text(
                "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                "extendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid\n"
                f"subjectAltName=DNS:{host}" + (f",IP:{address}" if usable(address) else "") + "\n"
            )
            run(
                OPENSSL, "req", "-new", "-newkey", "rsa:2048", "-sha256", "-nodes",
                "-subj", f"/CN={host}", "-keyout", str(leaf_key), "-out", str(request),
            )  # fmt: skip
            run(
                OPENSSL, "x509", "-req", "-sha256", "-in", str(request), "-CA", str(ca),
                "-CAkey", str(ca_key), "-set_serial", "0x" + os.urandom(16).hex(),
                "-days", str(LEAF_DAYS), "-extfile", str(extra), "-out", str(leaf),
            )  # fmt: skip
            until = datetime.now(timezone.utc) + timedelta(days=LEAF_DAYS - 30)
            wanted.write_text(f"{tag} {address}\n{until.isoformat()}")
    finally:
        os.umask(old)
    return ca, leaf, leaf_key


def chain(folder, ca, leaf):
    """Server and authority certificates in one file, and the authority's fingerprint.

    The iPhone app gets the fingerprint from the connection code. It then recognises this Mac
    without an installed certificate, so the server has to send the authority along.
    """
    both = Path(folder) / "chain.crt"
    both.write_text(leaf.read_text().rstrip() + "\n" + ca.read_text())
    return both, hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca.read_text())).hexdigest()


def fresh(note, expected):
    try:
        names, until = note.read_text().split("\n")
        return names == expected and datetime.fromisoformat(until) > datetime.now(timezone.utc)
    except (OSError, ValueError):
        return False


def remote(app):
    """Mark every request from the phone door. A client cannot set or clear this mark."""

    async def door(scope, receive, send):
        await app({**scope, "pantry.remote": True}, receive, send)

    return door


class Door(uvicorn.Server):
    """Two servers share one process, so one handler has to stop both."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def serve(doors):
    loop = asyncio.get_running_loop()

    def stop():
        for door in doors:
            door.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, stop)

    async def one(door):
        try:
            await door.serve()
        finally:
            stop()

    await asyncio.gather(*(one(door) for door in doors))


def main():
    port = int(os.getenv("PANTRY_PORT", "8731"))
    phone_port = int(os.getenv("PANTRY_PHONE_PORT", "8743"))
    address, host = lan_address(), host_name()
    # Loopback is accepted so that the whole flow can be tested without opening the network.
    if not address or not (usable(address) or address == "127.0.0.1"):
        sys.exit("No private network address was found. Connect this Mac to Wi-Fi and try again.")
    local = Path(os.getenv("PANTRY_LOCAL", ROOT / "local"))
    ca, leaf, key = certificates(local / "phone", host, address)
    both, fingerprint = chain(local / "phone", ca, leaf)
    os.environ["PANTRY_HOSTS"] = f"{host},{address}"

    import app

    app.app.state.phone = {
        "url": f"https://{host}:{phone_port}",
        "address": f"https://{address}:{phone_port}",
        "certificate": str(ca),
        "fingerprint": fingerprint,
    }
    # Client addresses and search words would otherwise appear in the terminal.
    common = {"access_log": False, "log_level": "warning", "proxy_headers": False}
    mac = uvicorn.Config(app.app, host="127.0.0.1", port=port, **common)
    phones = uvicorn.Config(
        remote(app.app), host=address, port=phone_port, lifespan="off", limit_concurrency=100,
        ssl_certfile=str(both), ssl_keyfile=str(key), **common,
    )  # fmt: skip
    print(f"This Mac: http://127.0.0.1:{port}")
    print(f"Phones:   https://{host}:{phone_port} (choose Phones on the Mac page to connect one)")
    asyncio.run(serve([Door(mac), Door(phones)]))


if __name__ == "__main__":
    main()
