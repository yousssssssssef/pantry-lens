# Nutri in motion

Sprout is the selected Nutri design. Open [index.html](index.html) in your local checkout. The walkthrough uses the bundled character and [Nutri fonts](../../../static/nutri/). The 27-second silent video is a sample playthrough.

Use the seven scene buttons to jump around or follow the prompts. Try a blurry scan, a nearly correct guess, and the help option. Move a pointer around the scene or tap Nutri. On the greeting screen let Nutri doze off, then tap to wake up. Audio cues are optional. Pause freezes the motion and lets scans finish immediately. The browser's reduced-motion setting starts the walkthrough paused.

The optional nickname and earned stickers stay in browser local storage for this origin. Submit an empty name to remove a nickname. Restart returns to the greeting while preserving the journal. The demo uses fictional labels, with no camera or product database.

## Performance notes

Nutri loves tiny details, sometimes loses a stripe and treats a second attempt as normal. The goal is to share a discovery. A user who asks for help gets the sticker too.

- **Greeting** — eyes arrive before the spring-driven head. The leaves follow the head. A quick wave returns to a soft idle.
- **Reading** — gaze locks onto the pack, the lens sweeps the code and the hand drops. A miss folds the leaves inward and suggests an action.
- **Discovery** — compress, hop, land, recover. Reserve the big gestures for a shared win or direct touch.
- **Attention** — quiet smile, level head and small nod. Leave the wording visible until the reader advances.
- **Return** — remember a name and specific discoveries. No streaks or time pressure.

The SVG is assembled from the original Sprout groups. motion.js controls the pose, gaze, blink, inertial head movement, spring accents and particle effects. app.js contains the scene transitions, fictional product data, character copy and optional synthesized UI sounds.
