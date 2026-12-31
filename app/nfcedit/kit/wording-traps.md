# Wording traps, and how to revise after a failed take

Open this before revising a prompt, and whenever something unwanted shows up in a take.

Each trap below came from real takes: what the text said, what the model drew, and what replaced it. The faults are the team's; the weak and strong lines are retold in the example world (a diner at night) to show the wording. Apply a rule by its sense, not by its letter. Status in brackets: **[worked]** the replacement gave the wanted frame; **[failure seen]** the old wording was seen to break the frame, the new one is in use but was not compared separately; **[being tested]** adopted, no result yet. Offer a "being tested" rule to the person as a try, not as a fact.

## 1. What is named gets drawn

**1.1 A word with a famous picture behind it.** A word for low lumps of loose material drew tall cones: the model drew the best-known picture of that word. Give size and shape by number and by the body. [failure seen]

```text
weak:    a mound of sugar on the counter
strong:  a low spill of sugar on the counter top, a finger high, a palm across
```

**1.2 The word you are moving away from.** "Almost head-on, a little from the side" gave a head-on view: the model drew "head-on". Write the departure as a number and as what it shows. [failure seen]

```text
weak:    almost head-on, a little from the side
strong:  turned about 20° from the lens: the near end of the counter is larger than the far one
```

**1.3 A name that can be printed.** A button called by the word printed on it: the model printed the word on the button and blew the button up to half the frame. Describe a thing by size, material, place and neighbours. The same goes for signs: describe the sign, not its words. [failure seen]

```text
weak:    her finger presses the ON button
strong:  her finger presses a round steel button the size of a coin, to the right of the till
```

**1.4 An off-screen thing as the reason for a look.** If a look is given a named target that is not in the shot, the target is named, so it may be drawn. Write the direction of the gaze. [being tested]

```text
weak:    she lifts her eyes to the kitchen door
strong:  her eyes lift, past the right edge of the frame
```

**1.5 To keep a thing out, remove every description of it.** One texture word attached to a far landmark gave that texture in close-up. The word was not softened: every description of that thing was removed. [failure seen]

**1.6 A light source outside the frame.** A source described as a thing ("the sun is behind the dust, a pale glowing patch") put a disc and a bright spot into the frame. Write the place beyond the edge of the frame and what the light does in the frame. [failure seen]

```text
weak:    a street lamp is behind the rain, a pale glowing patch
strong:  the street lamp is outside the frame, high above its top right corner: its light
         slants down through the rain on the glass from the upper right
```

**1.7 A negation that names a visible thing.** "No people", "never the sky", "nobody else" tend to draw the thing. Write the visible state, and count people: "Exactly one person in the film: Mara @이미지 1 ." For a visible state: "the skin whole, smooth and dry", not a "no …" phrase. Negations that name nothing visible ("no cuts", "No music") are fewer the better.

**1.8 Comparisons.** "As if", "like a …": the model may draw the second thing.

**1.9 A thing already in the location picture.** If the picture of the place already has the thing (a counter, a table), write "the only counter"; otherwise there may be two.

## 2. Details that spread

**2.1 A detail in a general block spreads to every shot.** One drop of sweat wanted in one close-up, plus "drops of sweat" in a general block about the picture, gave beads of water in front of faces in several shots. Write a detail only in the shot that needs it. Do not write drops, sweat or water unless the person asked. [failure seen]

**2.2 Words about clothes with a video element of the character.** A character with a video element kept coming out dressed wrong. The text still had words about her clothes, some of them in the light lines. Remove every word about clothes, in every block: clothes come from the element. [being tested]

**2.3 A body's verb on a thing next to a person.** Loose ground "spitting" from under a character's boots: the character began to spit. For a thing use a thing's verb: "gravel flies out from under her boots". [failure seen]

## 3. Elements

**3.1 A close-up texture picture as an element.** A close-up of a surface was attached to show its texture; the model put every shot on that surface. Use one asset where the thing is seen whole in a wide view; describe the texture in text. [failure seen]

**3.2 A thing unlike its asset: strengthen with the tag, not with words.** Write `100% as in @이미지 3` where the thing is seen. A detailed description inflates the thing: something low became large after three rounds of extra words. [failure seen]

**3.3 Enlarge a small thing before describing it.** For three versions a small thing was described from memory, and the description did not match its asset. Before describing a thing in words, crop and enlarge it on the reference and check the description against what is visible.

**3.4 Do not argue with the picture.** The text never re-describes the look and never corrects the image ("the image shows it smaller"). It adds scale, state and pose.

## 4. Do not write

- "shaky", "jittery", "documentary-style" for a camera;
- holds, settles, eases, creeps, slowly, gently, barely in a camera sentence, unless stillness is intended ("locked frame");
- the names of camera equipment;
- "freezes", "holds the pose" for a person;
- "centered", "symmetrical", "square to the lens", "almost into the lens";
- "somersault" (give the direction and the order of phases);
- "ramps", "gradually" for speed;
- a pointer at someone else's work ("in the style of …"): describe the technique in plain words instead, e.g. "a slow push-in on a face while the background stays still";
- the same rule twice in two wordings: it doubles the weight and muddies it.

## 5. Optional look lines

The default STYLE line is enough for the workshop. If the person asks for a specific look, describe the visible property, in one line, in STYLE. Wordings the team has used:

- anamorphic lens: "shot through an anamorphic lens: very shallow depth of field, soft foreground and background, out-of-focus lights are tall ovals, a horizontal flare, straight lines bow a little toward the edges of wide frames";
- an ungraded look: "a flat log-encoded image, low contrast, to be graded later: blacks are lifted dark grey with readable detail, whites are a dull grey, every colour is a less saturated version of itself";
- "fine film grain";
- low light: "low light: one source of the place, most of the frame in shade, blacks keep their detail".

These are stylistic choices, not requirements, and a look line was not shown to help every scene. Never base a look on an existing film.

## 6. Revising after a take

**6.1 A revision is a rewrite of the place that is wrong.** The text keeps only the wanted result, with no trace of the old version.

```text
weak:    The camera is no longer frontal, now it is three-quarter instead.
strong:  Three-quarter view, her LEFT shoulder nearest the lens.
```

After a revision, find the phrases in other blocks that now contradict it and remove them. Case: for three versions a character did not do what the corrected line said, because lines in other blocks still described the old framing and argued with the fix. [being tested]

**6.2 A failure usually has a cause in the text.** When one thing breaks, look for the cause in the prompt and fix that place. The cause you name is a guess, not a diagnosis: say so. Do not rewrite words across the whole prompt for one failure.

**6.3 If the failure was not there before, read before adding.** Case: a second copy of a landmark appeared and 600 characters were added to remove it. The prompt swelled; four versions earlier there was no second copy, so something added in between had caused it. First compare with the version where the failure was absent and remove what was added. [failure seen]

**6.4 Do not name a cause from one screenshot.** Look at the whole take.

**6.5 The working version is the source of truth.** Patch sections; do not rewrite the whole prompt unless asked or unless its structure is rotten. One version, one change. An experiment is a new version next to the working one, not a replacement. Keep a short note of the person's fixed decisions so later patches do not undo them. Two rounds of patching, then hand it over.

**6.6 Where to patch, by fault:**

| Fault in the take | Where to look |
|---|---|
| a character drifts, a wrong person or thing | the tag in that shot's `In this shot:` line and beats; then POSITIVE CONSTRAINTS |
| an invented or wrong place, the location picture's angle copied | the location line in SPATIAL LAYOUT |
| weak geography, sides flipped | SPATIAL LAYOUT, then the `In this shot:` and `CAMERA:` lines |
| an empty or wrong first frame | the `First frame:` line |
| a wrong gaze or body facing | the beats of that shot; check the three-quarter rule |
| she looks into the camera | add the gaze direction to the beat |
| a dead camera | the `CAMERA:` line: one move with a time, a size and a cause; remove words of rest |
| a wrong view or an impossible distance | the `CAMERA:` line |
| flat or wrong light | LIGHTING and the shot's `Light:` line |
| floating or rubbery motion, teleporting | the beats: phases, weight, cause |
| an event skipped | first check that it is readable and has enough seconds; then split the shot |
| a wrong voice, wrong timing of the line | the line inside its shot; SOUND |
| background music | the music sentence in STYLE; music words elsewhere in the text |
| subtitles | a line repeated, or an action tied to a quoted word |
| a prompt that keeps growing | remove duplicates first, then restated geography, then descriptions of the look |

If you have higgsfield-film-take-check, use it to name the fault before patching.

**6.7 Say what is yours.** An untested version is not a solution. Keep what the takes showed apart from guesses about why. A rule of this skill is a default, not a fact about the model.
