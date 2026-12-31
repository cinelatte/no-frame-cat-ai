# Several shots in one prompt, and continuity

Open this for any prompt with two or more shots, for a chain of prompts that must cut together, or when a thing, an injury or a light changes state during the clip.

A cut changes the camera. It does not change the physical truth of the scene. Only visible action on screen changes the state of the world.

## 1. Know the place before writing

The place comes first. If you understand how it looks and where everything is, the takes get better; strange placements usually mean the writer did not understand the place.

**Think of the place as a box with the camera inside.** Know what is in front, behind, left, right, above, below; what is in the foreground, the middle distance and the background. For an open place with no walls: stand in the middle and know the surroundings all the way round.

**Anchors.** Tie every person, creature and thing to a thing that is visible in the location picture: "at the near end of the counter", "one step in front of the door". Always name the support: stands on the floor, sits in the booth, leans on the counter.

**What is behind the camera.** The model does not know what it does not see. What is not in the picture it fills with more of what is in front, and people start walking to the same point. So:
- for every side that the location element does not show, give a description in words, or attach a reverse-view element (if you have higgsfield-film-asset-prompts, it can make one);
- in every shot that looks at such a side, say what is there.

**What the camera sees from each side** (start from a wide view with the person facing the camera):

| Camera at | What we see of the person | Where they look in the frame | Sides and background |
|---|---|---|---|
| the front wall (the wide view) | the face | toward the camera | as in the wide view |
| the left wall | the right side, the right profile | to the right | the wide view's background is on the left |
| the opposite wall | the back | away, into depth | left and right swap; the background is what was behind the wide camera |
| the right wall | the left side, the left profile | to the left | the wide view's background is on the right |
| low, at foot level, looking up | feet near, head far | — | ceiling or sky behind the head |
| high, looking down | head near, feet far | — | floor or ground behind |
| at or under a thing | the thing near, the person far, to one side | — | by the camera's place |

If the person turns, recount: the side of them that faces the camera's wall is the side we see.

**A place-sheet for yourself** (never in the prompt):

```text
PLACE: tags · where the middle is
FRONT (the main view, tag): …      BACK (behind the main camera): …
LEFT: …   RIGHT: …   ABOVE: …   BELOW: …
DEPTH of the main view: near … / middle … / far …
ANCHORS: thing — side, depth, side of the frame — size
WHO WHERE: @tag — at which anchor, on what — facing where
LIGHT: where the source is, where shadows fall
CAMERAS: camera on side … looking at side … → frame left …, frame right …, background …
NOT IN THE PICTURES (describe in words or ask): …
```

Into the prompt go: the order by depth, the sides of the frame, the anchors with tags, and sizes against a body.

## 2. The ledger (for yourself, never in the prompt)

Before writing connected shots, note:
- **world:** landmarks, routes, the action line, which side the camera keeps, and so who reads left and right;
- **marks:** where each person starts, moves, stops, turns, exits;
- **things:** what exists, who holds it, in which hand, where it lands, when it changes owner;
- **body state:** dirt, wetness, injuries, torn clothes, a limp, breath;
- **light:** which sources are off, on, born in this shot, blocked, moving;
- **lines:** who speaks, the exact line, start and end, who reacts silently;
- **in and out for each shot:** what the first frame inherits, what the cut hands on.

For each shot:

```text
IN:      what is true at the first frame because of the previous shot
CHANGE:  the one event this shot adds
OUT:     what must be true at the cut
```

This shows up in the prompt only as content: the `First frame:` line, the `In this shot:` lines, the beats and the constraint lines. Never as a new block.

## 3. Handing state across a cut

- **A changed state is repeated once, in the next shot's `In this shot:` line:** new positions; a thing's new place, owner and hand; a new injury, dirt or wetness; a light state; a gaze that motivates the next shot. Repeat only what changed or what the story needs.
  - strong: "The thermos @이미지 3 on the counter top by her right hand."
  - weak: "Everything remains wet, realistic and detailed."
- **Reaction residue.** If a shot ends on a reaction that causes the next action, carry its physical trace into the next shot: a held gaze, a tight jaw, a half-raised hand.
- **Movement across shots:** the start mark, the path, the direction on screen, the stop mark, and whether the move finishes in this shot. A person never appears somewhere the previous shot did not take them.
- **Lines across cuts:** keep the order, who speaks, who listens and where they look. Never restart a line.
- **Things are stateful:** what, who holds it, which hand, where it is put, whether it is visible, hidden, dropped or left behind. Show a change of owner on screen.
- **Light is a story object.** Do not let a source appear early because the location picture contains it. A source born in a shot gets its exact time and its effect on faces and surfaces.

## 4. Things that are moved

For a thing that slides, rolls, is lifted, dropped, thrown, handed over or opened, write: the approach, the contact, the direction of the force, the path with its screen direction, the release, where it comes to rest.

- strong: "Her fingers press onto the tag and push the key across the table toward him, from the middle toward the left of the frame; it stays flat and stops at the table edge within his reach."
- weak: "She slides the key to him."

Give a mechanism its steps: how the door, the switch or the lid works, in order.

## 5. Sides across cuts

- **Name the action line first:** person to person, a walking route, a table, a doorway. "The camera stays on the same side" means nothing without the line.
- **Write sides in frame terms,** the same on every cut: "@A stays on the left of the frame, @B on the right, on every cut; the camera stays on this side of them."
- Compass words are for your own planning; the prompt gets frame terms.
- Over-the-shoulder coverage stays on one side: "across @B 's near shoulder toward @A ; @B keeps the right edge of the frame, @A the left."
- Break the line only on purpose, and say so: "Intentional axis break: from this shot on, @A reads on the right."
- If the camera crosses to another side of the place, do not repeat the old side formulas word for word: recount the sides and write them in that shot's lines.
- A pan never implies a new camera side. For a pan or reframe: what reads left, middle and right before; the move and its trigger; what reads left, middle and right after.
- A rolled horizon is not a change of side: it tilts the frame and never mirrors left and right.

## 6. Shots that differ

Neighbouring shots should differ in at least one of: side, angle, height, view. The model tends to make symmetrical frames, level angles and even moves; real filming is not like that.

- The main figure off the middle; the horizon not through the middle.
- A real thing of the place close to the lens.
- The camera a little off the axis of movement.
- The camera move alive: late, catching up, flinching on a hit.
- A crowd not in formation.

## 7. Three shots in thirty seconds

The usual rhythm for 30 s is eight to ten shots of 2–5 s. With three shots each one is long, so:

- Give each shot one job: for example arrive, speak, react.
- Make the long shots travel: a camera path with checkpoints by time, and beats spread over the whole shot. From about 7 s a shot without movement goes dead.
- Put the line in the middle shot, on the view where the lips and eyes read (47° or 63°), with a beat of breath before it and a living pause after it.
- Keep the last shot the shortest (5 s or less), medium or close, with one action and one change (a look, a light, a hand).
- Change size, height and view on every cut.
- State the cuts once in SHOT STRUCTURE and make the shot headers match.

One shot only: write "Single continuous take, no cuts, real time" in SHOT STRUCTURE and put all the timed beats in SHOT 1.

A shot that is in the prompt only to set the state of the scene (where people stand, the weather) does not need polish. A shot that already worked and stays for context is cut down to one or two phrases: the point, the context that matters, and where the characters end up.

## 8. A chain of prompts

Seedance remembers nothing, so each prompt in a chain is complete on its own.

- The first-frame state of each clip equals the last-frame state of the clip before it, described in words. One state per clip.
- Do not repeat what already happened.
- In a chain meant to cut together, the camera is still moving at the end of the last shot.
- Do not split a long shot into two prompts only because it is long: one generation runs up to 30 s. Do not suggest extending a finished video as a way to cut a long shot in two: it lowers the quality.
- The total length of video references attached to one generation was, in the team's experience, no more than 30 s. Count the seconds before writing.

## 9. Check before handing over

1. Does each first frame match the previous shot's last state?
2. Does each shot change one main thing?
3. Is the outgoing state clear?
4. Are marks, things, injuries and light unchanged unless shown changing?
5. Are the lines in order?
6. Does the camera keep its side, or declare the exception?
