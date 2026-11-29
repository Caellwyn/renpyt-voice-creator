# Ren'Py Voice Creator

Add AI voice-over to a Ren'Py game without editing its scripts. The app reads every line of dialogue using the game's own copy of Ren'Py. You then give each character a voice, have a local AI "director" suggest how each line should be delivered, and generate the audio on your own GPU. Installing the result adds one small script to the game that plays the clips through Ren'Py's auto-voice. The game's own scripts are not touched.

Everything runs on your computer. Nothing is uploaded anywhere.

![The Script tab: every line of a scene with its speaker, voice, status and the director's suggested delivery, and one line's clips and direction open on the right](docs/screenshots/script.png)

<!-- A short demo clip goes here. -->

*The screenshots and demo show the app voicing [Doki Doki Literature Club!](http://ddlc.moe) by Team Salvato. This project is not affiliated with Team Salvato; see [Credits](#credits).*

**Status:** early. It has been used to voice parts of two games, one on Ren'Py 8.2 and one on Ren'Py 6.99, on one Windows laptop. Nobody has voiced a whole game with it yet, so expect rough edges, and please report them.

## What you need
- Windows with an NVIDIA GPU that has 8 GB of video memory or more. It has only been tested on an RTX 4070 laptop GPU. Mac and Linux aren't supported yet, and neither are AMD or Intel graphics.
- [Ollama](https://ollama.com/), installed and running. It runs the director; the app downloads the director's model for you.
- About 30 GB of free disk space for the speech engines and models, plus space for your clips.

That's all you install yourself. The starter fetches the rest.

## Installing
1. Download the latest release zip from the project's Releases page on GitHub, and unzip it anywhere.
2. Double-click **Start Voice Creator.bat**. Windows may warn that the file came from the internet; choose **More info**, then **Run anyway**.
3. The first time, it offers to install [uv](https://docs.astral.sh/uv/), a small program that runs the app's Python side and downloads the Python it needs. It goes in your user folder and doesn't need administrator rights. Getting Python ready then takes a minute or two, and your browser opens on the app.
4. The opening page checks your computer and lists what's missing, with a button for each: setting up the speech engines and models (about 21 GB, which takes a while; you can start a project meanwhile), and downloading the director model through Ollama.

Keep the starter's window open while you use the app; closing it stops the app. Double-clicking the starter while the app is running just opens it in your browser. If something else on your computer already uses port 8765, set the environment variable `RVC_PORT` to another port.

### From the source code
To run a copy of the source code rather than a release, install [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/) 20 or later. The starter then builds the app's pages the first time. Or, from a terminal:

```
cd frontend
npm install
npm run build

cd ../backend
uv run voicecreator setup
uv run voicecreator --open
```

`setup` builds a separate Python environment for the speech engines and downloads the models. `uv run voicecreator setup --check` reports what is already in place without changing anything, and `setup --whisper` also sets up Whisper, which only checks clips. The opening page does the same checks and setup with buttons.

A graphics card with less than 8 GB of video memory still works on Windows, but slowly, as the models spill into the computer's main memory; the opening page says so first.

To make a release zip, run `python scripts/make_release.py`. It builds the pages and writes `release/RenpyVoiceCreator-<version>.zip`, ready to attach to a GitHub release.

## The workflow

The tabs across the top are the steps in order: **Cast** to give each character a voice, **Script** to direct, voice and listen to scenes, and **Install** to put the audio in the game. **Jobs** and **Settings** support all of them.

Do one scene from start to finish before you do the rest. You'll learn what your voices sound like on real lines, and fixing a voice costs much less before a thousand lines use it.

When you choose a first scene (step 1), a guide walks you through it on each tab: it says what to do next and why, and outlines the control to use. It keeps the director out of the way until you've heard your voices and tried a retake, then shows you directions by hand, the director, and installing. It steps back as you learn each part, and skips what you already know in later projects. **Skip the guide** turns it off; **Show the guide again** in Settings brings it back.

### 1. Start a project

On the opening page, choose your game's folder (the one that contains `game/`) and give the project a name. The app runs the game's own Ren'Py to list every line of dialogue, which takes about a minute for a large game. It works from the compiled `.rpyc` and `.rpa` files, so it doesn't need your source scripts. Older Ren'Py versions (6.99 and 7) work too: where their own export can't read compiled scripts, the app runs its own export inside the game instead.

Each line is identified the same way Ren'Py's translation system identifies it: its label plus a short code made from its text. That's what lets the game find the right clip later.

The app also follows the story from the `start` label inside the game's Ren'Py, to learn which scene comes first in play. When the extraction is done it suggests a first scene: where the game begins, and a few easy ones with few characters and not many lines. **Start here** opens the Cast tab on that scene's characters.

Projects are kept in `%USERPROFILE%\RenpyVoiceProjects`, one folder each. When you change the game's script, press **Extract again** at the top of the project. **Delete this project**, under Settings, removes a project's folder with its clips; the game is never touched.

### 2. Cast: give each character a voice

The Cast tab lists every speaker the script uses, by its character variable (`e` in `e "Hello."`), with the character's display name beside it. **Narration** is every line with no speaker. Choose a scene at the top of the list to see only the characters in it.

Pick a character. Their page has three parts:
- **Who speaks their lines.** **Everywhere** is the voice for all of their lines. With a scene chosen, **In …** gives them another voice in that scene.
- **Voices:** the voices this character speaks with. **New voice for …** makes one. A character's first voice speaks all of their lines.
- The selected voice's **character sheet and reference clip** (step 3).

Most games need a few exceptions:
- **A scene:** give a character a different voice in one scene, for example when "???" is a different person in different scenes, or when one chapter is narrated by someone else. **Scene by scene** lists every scene they speak in; click a scene's name to read it on the Script tab.
- **A range of lines:** under **Ranges of lines**, set a file and first and last line numbers.
- **One line, or a stretch of lines:** do this on the Script tab, where you can see the dialogue (step 6).

The narrower choice always wins: a single line over a range, a range over a scene, and a scene over "everywhere".

A character can have several voices: a younger self in a flashback, or a hoarse voice for one scene. Make another with **New voice for …**; it can start from the first one's "Who the character is". **Use a voice from someone else…** lets two characters share one voice, such as narration spoken by the main character. Wherever you choose a voice, a character's own voices are offered first. Voices that no character has yet are listed at the bottom of the list, with **Give it to…**.

Narration can be spoken by a narrator or by a character as their inner thoughts. Tick **These are that character's inner thoughts** when narration belongs to the main character's head; the director then delivers it as thought, not as a narrator's voice.

<!-- Screenshot to retake: a character's page on the Cast tab, with their voices and the voice editor. -->

### 3. Give each voice a reference clip

Every voice is copied from a short **reference clip**. The clip decides how the character sounds in every line, so choosing it well matters more than anything else.

Each voice has a **character sheet**, which saves as you type:
- **How the voice sounds:** age, pitch, accent, manner. For example: "A young woman in her twenties, bright and quick, slightly husky, a little teasing." This is used only to design reference clips.
- **Reference sentence:** what each designed clip says. The copy picks up the clip's mood, so write something this character would actually say, in the tone you want most of the time. A shy character's sentence should sound shy.
- **Who the character is:** what the director is told about the character: personality, how they talk, their relationship to the others. This is the character description the director sees for every scene they're in. The director treats each voice as its own character, so a second voice for someone needs this too.
- **Notes:** for you only.

Then make candidates:
1. Press **Design candidates** to have the voice-design model make a few clips from the description. Each attempt comes out different, so make four or more.
2. Or press **Add my own clip…** to use a recording you have, such as an actor's audition or your own voice. About 5–15 seconds of clean speech works best. Type exactly what it says into **What the clip says, word for word**. If the transcript doesn't match the audio, the copies come out garbled.
3. Under each candidate, **Try on 3 lines from** a scene to hear it say real dialogue. A clip can sound fine on its own and wrong in the story. **Try all … on 3 lines from** has every candidate say the same lines, so you can compare them.
4. Press **Use as the voice…** on the one you like. It becomes version 1 of the voice.

<!-- Screenshot to retake: a voice's character sheet beside its clip and designed candidates. -->

You can change your mind later. Choosing another candidate makes a new version and marks the clips made with the old one as out of date, so you know what to redo. **Earlier versions** lets you go back. **Rename** changes a voice's name; its clips stay where they are.

### 4. Tell the director about your story

The director is the language model running in Ollama. Before voicing, it reads a scene and writes a short direction for each line, such as "Quietly, embarrassed, trailing off". The speech engine follows those directions (see Engines below).

The director only ever sees one scene at a time, plus what you write for it. On the Script tab, choose a scene and open **What the director is told**:
- **About the story:** the premise, the setting, the tone. It is given with every scene.
- **Where this scene sits in the story:** what has just happened, and what the characters know and feel going in.
- **Notes on the scene:** normally the director reads the whole scene first and writes these itself. Anything you write here replaces its read-through.

Together with each voice's **Who the character is**, this is the best way to get directions that fit. A director that doesn't know two characters are old friends will direct them as strangers.

### 5. Direct and voice a scene

On the Script tab, choose a file or a scene in the tree on the left. Two steps sit above the lines:
1. **Direct:** the director writes a direction for every line in the scene. Read them in the last column. Click a line and edit its direction in the panel if it's wrong; your edits are never overwritten when you direct again.
2. **Voice:** **Voice what's missing** makes clips for lines that have none or are out of date. **Redo all shown** makes new clips for every line shown, except the ones you've approved.

Before a job starts you're told how many lines it covers and roughly how long it will take. Jobs run one at a time in the background; follow them on the Jobs tab, where you can pause or cancel them. Clips made before you cancel are kept.

Listening is the real check. If you like, Whisper (a speech-recognition model) can also listen for clips where it hears different words: press **Check … unchecked clips** in the Voice step, or switch the automatic check on in Settings to have it run after each voicing run. It catches clips that are badly broken, such as a garbled or silent clip or a skipped line, but not poor delivery, and it misses some broken clips and flags names or stretched words that are fine. It's most useful for long runs you won't listen to straight away. Whisper isn't installed until you want it: **Set up Whisper** in Settings downloads it, about 1 GB.

### 6. Listen and fix lines

**Play**, above the list, plays the lines shown one after another, from the selected line, moving along as it goes; press it again to stop. With the list selected, keys act on the line in the panel: Space plays or pauses it, A approves it (or unlocks it), X rejects its clip, R makes another take, and Esc closes the panel. The « beside the tree hides it for more room.

Click a line to open its panel on the right. There you can:
- **Change** what's spoken, for a word the engine says wrong or a `[variable]` it can't know. The game's text stays the same.
- Change its **direction**.
- Change **Voiced by** for just this line, or make a **New voice for …** right there.
- Play its takes. The one in use is at the top and the newest after it. **Use this one** switches to another take; if the line's direction has changed since that take was made, its direction comes back with it. **Approve** locks a take, and **Delete** removes takes you don't want.
- **Make another take.** Each take comes out a little different, so a second or third try is often all a line needs.
- **Don't voice this line**, for a sound effect or a line you'd rather leave silent.

#### More room for a line that won't come out right

**More room for this line** widens the panel: the tree and the scene's tools fold away, and the takes sit side by side with the words and direction each was given. **Try variations** makes takes with other wording, another direction and pace, another voice version or another engine. **Use this one, with its words and direction** keeps the take you like along with what made it, and **Try again from this** puts a take's settings back in the form. **Less room** gives the script its room back.

#### Changing many lines at once

Shift-click a second line to select every line between the two. Ctrl-click adds or removes one line. Ctrl+A selects every line the filters show, and the tick box at the top of the list does the same. Esc clears the selection.

With more than one line selected, the panel on the right acts on all of them:
- **Voiced by** gives the whole stretch to another voice. This is the quick fix when you find a run of narration that belongs to someone else. Choose **Whoever the cast says** to undo line-by-line choices.
- **Direct these…** has the director write new directions for just these lines. It still reads each of their scenes whole first, and directions you wrote yourself are kept.
- **Voice them again**, **Approve**, **Unlock**, and **Reject the clips in use**.
- **Don't voice these lines**, **Voice them after all**, and **Delete the takes not in use**.

With the automatic Whisper check switched on, voicing ten or more selected lines counts as a voicing run, so Whisper checks the clips afterwards. Fewer than ten are treated as retries you'll listen to yourself.

The filters above the list (status, speaker, voice, and a text search) make selections easier. For example, choose a scene, the narration speaker and **Out of date** to see just the narration that needs redoing.

### 7. Install

On the Install tab, **Install** copies each line's chosen clip into the game's `game/voice/` folder and adds one file, `rvc_voice_hook.rpy`, that plays them. Launch the game and the lines are voiced. Lines without a clip stay silent, so you can install a scene at a time. Installing only adds files, and **Remove from the game** deletes every one of them again, so you can install a scene, play it in the game, and come back to change it.

The hook also switches voice on in a game that shipped without it (`config.has_voice = False`), and it replaces any `config.auto_voice` setting of the game's own; the Install tab warns you if there is one.

If you're the game's developer, the installed files are ordinary game files: Ren'Py's build includes `game/voice/` and the hook like anything else in `game/`.

**Build a voice pack** makes a zip of the same files, plus a short readme, for players or testers. They unzip it into the game's **main folder**, the one that contains `game/` and the program that starts the game, not into `game/` itself. A pack only fits the version of the game it was made from: a line reworded in another version stays silent.

## What the line statuses mean

| Status | Meaning |
|---|---|
| Unvoiced | No clip yet. |
| Voiced | Has a clip. ✓ means Whisper heard the right words; ? means nobody has checked it yet. |
| Out of date | The clip was made before something changed: the voice's version, the line's words or pronunciation, or its direction (for engines that follow directions). Voicing it again fixes it. |
| Flagged | A check found a problem: Whisper heard different words, or the clip is silent or an odd length for its text. |
| Approved (✓✓) | You've listened and locked it. It stays approved even if the voice, engine or direction changes later, and voicing never replaces it; the line's panel says what has changed since. Unlock it to redo it. |
| Skipped | Won't be voiced: lines with no letters, ones you marked, or ones matching a skip rule. |

## Pronunciation and skipping

Settings has **Words and lines** for the whole project:
- **Pronunciations:** when a name or word is said wrong everywhere, give the engine a spelling that sounds right, such as "Sen-say" for "Sensei". A plain respelling works better than writing the word in another script. It applies to every line, and the lines it changes show as out of date.
- **Lines to skip:** a pattern for lines that shouldn't be voiced, such as sound effects written as `*thud*`.

For a single line, use **Change** in the line's panel instead.

## When the game changes

Run **Extract again** after editing the script. Lines you didn't touch keep their audio. A reworded line gets a new ID in Ren'Py, so its old audio no longer matches; a banner offers to carry the old clip over to the reworded line (where it shows as out of date until you redo it) or to archive it. Archived clips are moved to the project's archive folder, not deleted.

## Engines

Each project voices lines with one of two engines; new projects use the directable one. Choose it on the Script tab, above the Voice step, or in Settings. Switching doesn't redo anything: a clip keeps whichever engine made it, so some lines can come from one engine and some from the other.
- **Directable voice (Qwen3-TTS CustomVoice):** speaks with the reference clip's voice and follows each line's direction. The voice can vary a little from line to line.
- **Steady voice (Qwen3-TTS clone):** copies the reference clip closely, so the voice stays the same from line to line, but ignores directions; the delivery comes from the reference clip's mood. Worth trying for a neutral narrator, or for a line whose voice drifts.

Candidates are tried on lines with the project's engine and each line's direction, so what you hear is what voicing gives. The directable engine speaks with a "speaker vector" that another model takes from the reference clip; designing candidates makes these for them straight away, so trying them doesn't wait.

Only one model fits on an 8 GB GPU at a time, so the app takes turns: it unloads the director before voicing and the speech model before directing. A model stays loaded until a different one is needed, so voicing one line after another doesn't wait for it to load each time.

A voicing job hands the engine four lines at a time. On an 8 GB laptop GPU that takes about as long as the audio it produces. **Lines voiced at once** in Settings changes this; set it to 1 if clips made together ever sound worse than clips made alone.

## Voices, consent and disclosure

- **Only copy a real person's voice with their permission.** Recording a friend, an actor or yourself is fine when they've agreed to it. Copying a voice actor, celebrity or streamer from their recordings is not, and in some places it's against the law.
- **Say that the voices are AI-generated.** Players appreciate knowing, and some stores require it: Steam asks developers to disclose AI-generated content when they submit a game.
- **Voicing someone else's game** for your own use is between you and that game's license. Before sharing a voice pack for a game you didn't make, check what its creator allows; many have fan-content rules.

## Tips
- Long voicing runs work a laptop GPU hard. The Jobs tab shows the GPU's temperature, and every job's log records it after each clip. If your machine overheats, raise it off the desk for airflow or lower **Lines voiced at once**.
- If a character's every line sounds wrong in the same way, fix the reference clip rather than redoing lines one by one.
- If directions keep missing the point of a scene, add to **Where this scene sits in the story** and direct the scene again. Directions you edited by hand are kept.

## Development
- Backend with reload: `cd backend && uv run voicecreator --reload`
- Frontend with hot reload: `cd frontend && npm run dev`, then open http://localhost:5173. It forwards API calls to the backend.
- Tests: `cd backend && uv run pytest`. Set `RVC_TEST_RENPY` to the folder of a Ren'Py SDK or any Ren'Py 8 game to also run an end-to-end test: it builds a six-line game on that copy of Ren'Py, then checks installing, voice packs and game updates inside the game's own engine.
- Projects are kept in `%USERPROFILE%\RenpyVoiceProjects`. Set `RVC_PROJECTS_DIR` to use another folder.
- [CLAUDE.md](CLAUDE.md) has notes on the code's layout and the lessons learned building it.

## Credits

The screenshots and demo clip show the app at work on the opening of **Doki Doki Literature Club!**, a free game by [Team Salvato](https://teamsalvato.com). Its characters, story and dialogue belong to Team Salvato. This project is not affiliated with or endorsed by Team Salvato, and no part of their game is included in this repository. The AI voices in the demo are this project's own and are not the official cast. Play the game itself, free, at [ddlc.moe](http://ddlc.moe), preferably before watching the demo.

## License

The app is released under the [MIT License](LICENSE): use it, change it and share it freely, including for commercial games.

It doesn't include any AI models. `voicecreator setup` and Ollama download them from their publishers, and each has its own license:

| Model | Used for | License |
|---|---|---|
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) 1.7B Base, CustomVoice and VoiceDesign | Speech | Apache 2.0 |
| [Whisper](https://github.com/openai/whisper), through [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Checking clips | MIT |
| [Qwen3.5](https://ollama.com/library/qwen3.5) 9B in Ollama, or any model you choose | Directing | Apache 2.0 for Qwen3.5 |

These are permissive licenses, but read them yourself before selling a game voiced with the app; this isn't legal advice.
