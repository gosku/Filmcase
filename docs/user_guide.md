# User Guide

Everything you can do with Filmcase, from the web app (chapters 1 to 3) and from the command
line (chapter 4). Chapter 5 covers using the web app on a phone or tablet.

## Contents

- [1 Library](#1-library)
  - [1.1 Managing folders](#11-managing-folders)
  - [1.2 Files that could not be imported](#12-files-that-could-not-be-imported)
  - [1.3 Automatic sync on startup](#13-automatic-sync-on-startup)
- [2 Images](#2-images)
  - [2.1 Gallery](#21-gallery)
    - [2.1.1 Filtering](#211-filtering)
    - [2.1.2 Bulk actions](#212-bulk-actions)
    - [2.1.3 Timeline (jump to a date)](#213-timeline-jump-to-a-date)
  - [2.2 Image Detail](#22-image-detail)
- [3 Recipes](#3-recipes)
  - [3.1 Explorer](#31-explorer)
  - [3.2 Importing, creating & deleting recipes](#32-importing-creating--deleting-recipes)
  - [3.3 Recipe Detail](#33-recipe-detail)
    - [3.3.1 Send recipe to camera](#331-send-recipe-to-camera)
    - [3.3.2 Create recipe card](#332-create-recipe-card)
    - [3.3.3 Distribution & versions](#333-distribution--versions)
      - [3.3.3.1 Creating a new version](#3331-creating-a-new-version)
      - [3.3.3.2 Grouping existing recipes](#3332-grouping-existing-recipes)
  - [3.4 Graph](#34-graph)
    - [3.4.1 Film simulation graph](#341-film-simulation-graph)
      - [3.4.1.1 Exploring a node](#3411-exploring-a-node)
    - [3.4.2 Recipe graph](#342-recipe-graph)
  - [3.5 Collections](#35-collections)
- [4 Management Commands](#4-management-commands)
  - [4.1 Running commands](#41-running-commands)
  - [4.2 Syncing the library](#42-syncing-the-library)
  - [4.3 Importing images](#43-importing-images)
  - [4.4 Rating images in bulk](#44-rating-images-in-bulk)
  - [4.5 Pre-generating thumbnails](#45-pre-generating-thumbnails)
  - [4.6 Inspecting camera slots](#46-inspecting-camera-slots)
  - [4.7 Comparing recipes](#47-comparing-recipes)
- [5 Using Filmcase on a phone or tablet](#5-using-filmcase-on-a-phone-or-tablet)
  - [5.1 Filters and navigation](#51-filters-and-navigation)
  - [5.2 Browsing images and recipes](#52-browsing-images-and-recipes)
  - [5.3 The graph and recipe cards](#53-the-graph-and-recipe-cards)
  - [5.4 Settings](#54-settings)

## 1 Library

The Library page lets you register the folders on your filesystem where your Fujifilm JPEGs
live. Filmcase uses these registrations to keep your catalog up to date automatically each
time you start the app.

### 1.1 Managing folders

Each row in the library table shows a registered folder path together with the last time that
folder was checked and the last time new images were found in it.

- **Add a folder**: click _Add Folder_ and use the filesystem browser to navigate to the
  directory you want to register. Subfolders are included automatically; you do not need to
  register them separately.
- **Sync now**: click _Sync now_ on a folder's row to re-scan just that folder on demand,
  without waiting for the next startup. New photos are imported and missing ones are taken out
  of the gallery, exactly as an automatic sync does. The row shows the scan's progress while it
  runs. This is how you pull in photos after un-ignoring them (see below).
- **Update path**: if you move a folder on disk, click _Update Path_ on its row and pick the
  new location. The folder's sync history is preserved, and the photos inside it keep their
  ratings and favourites: they are recognised at the new location rather than re-imported.
  If you point it at a *narrower* location instead, the photos that fall outside it are no longer
  in any library folder, and the next sync takes them out of the gallery. Their files are never
  deleted, so widening the folder again brings them back.
- **Remove**: click _Remove_ to unregister a folder. A confirmation appears showing how many
  images in the gallery come only from that folder, and offers two choices: remove the folder
  only, leaving its images in the gallery, or remove the folder and take those images out of
  the gallery too. Removing the folder only is immediate; removing its images too runs in the
  background (the row shows `Removing X/Y` and disappears when it finishes), so the page never
  hangs on a large folder. **Neither option deletes a photo file**; your files stay on disk. If
  folders are nested, removing the inner one never takes images the outer one still monitors.

### 1.2 Files that could not be imported

Each folder row shows how many of its files the sync could not import, linking to a page that lists
them with the reason and, for failures, the error message. Photos from other camera brands are the
usual bulk of it.

**None of these files has been deleted or changed.** They were never imported, so they are simply
not in the gallery. Filmcase remembers them so it does not re-read them on every sync, and examines
any of them again automatically if the file itself changes.

The page can be filtered by reason, which is how you find the handful of genuine errors among
thousands of "not a Fujifilm photo" entries. You can retry one file, retry every error at once, or
retry everything. Retrying a non-Fujifilm file that has not changed does nothing, and the page says
so on the row.

Images you [remove from the gallery](#212-bulk-actions) that came from inside a folder also appear
here, under **Removed from the gallery**. Retrying one un-ignores it, so the next sync imports it
again (its previous rating, favourite and album membership are not restored). Use _Sync now_ on the
folder's row to run that sync straight away rather than waiting for the next startup.

### 1.3 Automatic sync on startup

Every time you start the app with `make start`, Filmcase runs a sync pass across all
registered library folders before the web server comes up. New images are imported
automatically; images already in the catalog are skipped, and entries whose files have
disappeared are taken out of the gallery. See
[Library Sync](library_sync.md) for a full explanation of how the sync works.

On the full and Docker installs Filmcase also re-runs this sync on a schedule, so photos you
add or remove on disk appear without restarting the app. The interval is on **Settings >
Preferences > Library** (default 60 minutes; set 0 to turn it off). The lite install has no
scheduled sync; use the per-folder **Sync now** button there instead.

Two warnings can appear in a folder's **Sync** column:

- **Folder not found on disk.** The folder is registered but is not there, usually because an
  external drive is not plugged in. Nothing is removed from the gallery when this happens.
- **Skipped removing N missing images.** Most of the folder's images looked missing at once,
  which is far more often an unmounted drive than a real deletion, so the removal was reported
  rather than applied. Hover for the explanation and the command that overrides it.

---

## 2 Images

### 2.1 Gallery

![Images gallery](images/images_gallery.jpg)

The main gallery shows all imported images as a scrollable grid, newest first. As you scroll
down, older images load automatically; after you jump to a date with the
[timeline](#213-timeline-jump-to-a-date), scrolling back up loads newer images too.

#### 2.1.1 Filtering

A sidebar lets you narrow the gallery by recipe settings: film simulation, dynamic range,
grain, white balance, and other creative fields. Filters update the grid without reloading
the page.

Filtering is **faceted**: selecting a value in one field instantly updates the available
choices in every other field to only show combinations that exist in your library. You can
select **multiple values within the same field** (e.g. Provia and Velvia at once), and images
matching any of those values are shown. Values that have been selected but are no longer
reachable given the other active filters are shown greyed-out; unchecking a conflicting
filter brings them back.

You can also **filter by recipe** using the searchable multi-select at the top of the
sidebar. Choosing one or more recipes narrows all other filter options to that recipe's
images, and conversely, active field filters update the recipe list to reflect only recipes
that have matching images.

A **Clear all filters** link at the top of the sidebar resets everything in one click.

You can also enable **Rating first** to sort the grid by rating (highest first), so your
best-rated images always appear at the top.

#### 2.1.2 Bulk actions

The gallery supports **multi-select mode** for acting on several images at once. Click any
image card's checkbox (or click a card while another is already selected) to enter selection
mode, then open the _Actions_ menu to choose what to do with the selection.

- **Set rating**: a modal shows how many images are selected and the same star widget used
  in the image detail view. Pick a rating (or the ✕ to clear it) and confirm to apply it to
  every selected image at once. The gallery reloads when you close the modal so the updated
  star counts appear on the cards.
- **Remove**: a modal asks you to confirm removing the selected images from the gallery. No
  file is ever deleted from disk. An image whose file sits inside a registered library folder
  is also added to that folder's ignore list, so a later sync does not re-import it; you can
  undo that from the folder's [ignored files](#12-files-that-could-not-be-imported). An image outside any library
  folder is simply removed. The gallery reloads when you close the modal.

#### 2.1.3 Timeline (jump to a date)

A timeline runs down the right edge of the gallery, letting you jump straight to photos from a
particular time instead of scrolling through everything in between. On a computer it appears
when you move the pointer to the right edge; on a phone it fades in while you scroll and stays
long enough to tap. It is **navigation, not a filter** — nothing is hidden, the gallery just
scrolls to the date you pick.

The timeline's detail scales with how far back you go: the last two years are shown month by
month, the five years before that a year at a time, and older photos in three-year steps.
Clicking a mark travels there (the most recent photos of that period first); the timeline then
re-centres so the period you jumped to is expanded to months. Clicking in the space between two
marks jumps proportionally to the time between them. The marks reflect whatever filters are
active, so with a recipe or sensor filter on, the timeline covers just those photos.

The date you land on is saved in the page address, together with any active filters, so you can
**refresh or share the link and return to the exact same point in time**. Changing a filter keeps
your place in time (within the new filtered set), and the browser Back button steps back through
the dates you visited.

---

### 2.2 Image Detail

![Image detail view](images/image_detail_view.jpeg)

Clicking an image opens a full-resolution detail view with all of its EXIF information,
including the complete recipe the camera had active at the time of shooting.

From the detail view you can:

- **Browse** to the previous or next image within your current filter, without going back to
  the gallery.
- **Rate the image** using the star widget (0–5). Click a star to set that rating; click the
  clear button (✕) to reset it to 0.
- **View the recipe**: jump to the full recipe detail view for the recipe this image was
  shot with.
- **Set as recipe cover**: mark this image as the cover photo for its recipe, replacing
  whatever was shown before.

---

## 3 Recipes

### 3.1 Explorer

![Recipes explorer](images/recipes_explorer.jpg)

The recipes explorer lets you browse and search your entire recipe collection in one place.
You can filter by film simulation, dynamic range, grain, and other settings using the same
faceted filtering available in the image gallery.

Each recipe is shown with a cover image drawn from your library. The cover is
**customizable**: you can pick any photo associated with that recipe to represent it.

---

### 3.2 Importing, creating & deleting recipes

![Importing recipes from cards](images/import_recipes_from_cards.jpeg)

Recipes can be **imported** in three ways directly from the explorer, under the
_Import Recipes_ menu:

- **From a Fujifilm JPEG**: the app reads the recipe embedded in the file's EXIF data.
- **From a recipe card**: upload a recipe card image (a QR code shared by another
  Fujifilm shooter) and the recipe is added to your library automatically.
- **From JSON (OFR)**: paste an [Open Fuji Recipe](https://github.com/gosku/open-fuji-recipe)
  payload — a single recipe object or an array of them — and each recipe is created in
  your library. The result reports how many recipes were created, how many already-present
  recipes were named, and which entries could not be read. Recipes you already have are
  left unchanged.

Alternatively, you can **create a recipe manually** using the _Create Recipe_ button.
This opens a form where you can dial in every parameter (film simulation, tone, grain,
white balance, and more) without needing a source image or card. Settings that some
cameras lack, such as Clarity (absent on bodies before the X-T4 generation) and the
monochromatic toning sliders, carry an _N/A_ checkbox: tick it to mark the setting as
not applicable so the recipe matches one imported from a camera without that control.

![Create recipe manually](images/create_recipe_manually.jpg)

Selected recipes can be **exported as JSON (OFR)**. Enter multi-select mode, open the
_Actions_ menu and choose _Export as JSON (OFR)_: a modal shows the selected recipes as an
[Open Fuji Recipe](https://github.com/gosku/open-fuji-recipe) array, with a button to copy
the payload to the clipboard for sharing or importing elsewhere.

Recipes can be **deleted** using the multi-select mode. Click any recipe card's checkbox
(or click a card while another is already selected) to enter selection mode, then open the
_Actions_ menu and choose _Delete recipes_. A confirmation modal lists how many recipes will
be removed and offers an optional checkbox to also delete any recipe card files generated for
those recipes. Recipes that still have images associated to them cannot be deleted; the modal
reports these as failures and leaves them untouched. After a fully successful deletion the
page reloads automatically when you close the modal.

---

### 3.3 Recipe Detail

![Recipe detail view](images/recipe_detail_view.jpg)

The recipe detail view is the heart of the app. A **recipe** (the exact set of Fujifilm
camera settings that produces a particular look) is the central concept everything else
revolves around, and this page is where you manage one. It shows all of a recipe's settings at
a glance and lets you **rename** it (25 ASCII characters, matching the camera's own slot
naming rules; see [recipe_naming.md](recipe_naming.md)), **edit** its parameters, jump to the
**images taken with it**, and **send it to your camera**.

Editing is guarded: if the recipe has no images associated with it, every parameter can be
changed; once it has images, only the name is editable, so the camera settings stay faithful
to the historical shooting data tied to those photos. When a recipe is locked this way, you
can instead fork it into a new version (see [Distribution & versions](#333-distribution--versions)).

The settings sit at the top so the essentials are visible without scrolling. Scroll down for
more about the recipe: its **description**, when one has been set, and an **In collections**
section listing the collections the recipe belongs to as small cards — click one to open that
collection. The collections section only appears when the recipe is in at least one collection.

Below those is a **Related recipes** section: the most similar named recipes to the one you are
viewing, most similar first, shown as cards with a few of the recipe's photos, its film
simulation, and how close a match it is — both a percentage and a plain-language label such as
"Very close". Similarity is based on how close the two recipes' settings are and whether they
are for the same sensor, so an identical look built for a different sensor reads as very close
rather than a perfect match; these are the nearest looks in your library; click one to jump
straight to it. Other versions of the recipe
you are viewing are left out, since the version history already links those, and any other
recipe that has versions appears only once, as its closest version, so the list stays varied.
The section is hidden when there are no named recipes to relate to.

![Related recipes](images/recipe_related_recipes.jpg)

The most important tools on this page are described below.

#### 3.3.1 Send recipe to camera

![Sending a recipe to the camera](images/send_recipe_to_camera.gif)

Loading recipes onto the camera is one of Filmcase's most compelling features: Fujifilm ships
no official app that pushes recipes to a camera for this direct purpose, so this fills a real
gap.

It requires the camera to be connected to the computer over USB and set to the
**USB RAW CONV./BACKUP RESTORE** mode. To connect the camera successfully:

1. Set the camera to that mode in **Menu → Setup → Connection Settings → Connection Mode**.
2. Turn the camera off.
3. Connect the camera via USB.
4. Turn the camera on, and it should boot straight into that mode.

Once the camera is in that mode, clicking **Send to Camera** doubles as a connectivity check:
the first thing the app does is read all of the C1–C7 slots to populate the slot-selection
window. If the connection is healthy, every slot is shown along with the recipe currently
stored in it; if it is not, an error is displayed instead.

Once the slots load, you can be confident the recipe will push correctly. Select the slot you
want the recipe to go to (replacing whatever is currently there), and the write takes a couple
of seconds, depending on the recipe, the camera, and the cable.

#### 3.3.2 Create recipe card

![Recipe cards generated with the Aperture and Contact Sheet designs](images/recipe_card_designs.jpg)

Filmcase runs entirely on your own machine, but recipes are meant to be shared, whether with
other Filmcase users or the wider Fujifilm community. A **recipe card** is the tool for that:
a plain JPEG you can post to any social platform or chat that shows the full recipe as a
human-readable list **and** carries an encoded copy of it in a QR code that any QR reader can
scan. Filmcase ships with a built-in importer that reads the QR straight back into your
library, so whether your audience is another Filmcase user or just someone who wants to try a
new look on their own camera, a card is an easy way to pass a recipe along.

Because the recipe lives inside the image itself (both as text and in the QR), it survives the
EXIF stripping that social platforms apply to uploads. The QR is the same size and encoding
across every design, and colour and black-and-white recipes automatically show the relevant
fields (for example the BW tone fields for Acros/Monochrome sims, or `Color` for colour sims).

> **Note:** the QR encodes a plain, non-obfuscated JSON specification of the recipe. An open
> format for recipe transfer is in the works.

Three designs are available, selected from tabs in the creation modal:

- **Classic**: a square 1080×1080 card with a photo or gradient background, a translucent
  settings panel, and a corner QR. Options let you choose full or short field labels, a
  blurred or sharp background, and which side holds the info panel.
- **Aperture**: a portrait 1080×1920 (9:16, sized for Instagram Stories/Reels) card: a
  blurred, darkened version of your photo behind a hero image, frosted-glass parameter tiles,
  and a bottom "import" module with the logo and QR. The darkening gradient is tunable via the
  `RECIPE_CARD_APERTURE_SCRIM_TOP_OPACITY` / `RECIPE_CARD_APERTURE_SCRIM_BOTTOM_OPACITY`
  settings.
- **Contact Sheet**: a portrait 1080×1920 light "paper" spec-sheet listing every parameter in
  two columns over a blurred photo frame.

The photo-centric designs (Aperture and Contact Sheet) are built around a real example photo,
so they require a background image; the gradient-background option is offered only for Classic.
See [ADR 012](ADRs/012-pluggable-card-designs.md) for the design architecture.

![Recipe card creation](images/recipe_card_creation.jpeg)

#### 3.3.3 Distribution & versions

![Distribution and versions panel](images/distribution_and_versions.jpeg)

Finding a recipe online or dialing in your own is only the start of getting to know it. As you
shoot with a recipe you often discover parameters worth tweaking to move it closer to the look
you are after. Other times the original carries settings that are not to your taste: you might
prefer to turn grain off while keeping everything else the same, or drop clarity back to 0 to
avoid the shutter delay it adds when operating the camera. Recipes, in other words, evolve over
time, and it is useful to track that history by grouping related recipes into **version
timelines**.

Filmcase has this built in. When you first create or import a recipe it starts its own
dedicated timeline. From the recipe detail view you can add **new versions** of it, and you can
also **group recipes that already exist** so they share one timeline.

Finally, a panel visualises how your shooting with this recipe is distributed over time, broken
down by version: a bar chart plots image counts per time bucket, with a **W / M / Y** toggle to
switch the bucket size between week, month, and year.

##### 3.3.3.1 Creating a new version

If a recipe is locked (because it already has images), a _Create new version_ button forks it
into a tweaked copy, pre-populated with the current settings so you only change what differs.
Both recipes stay linked in the same timeline, letting the app trace how a recipe has been
refined across shoots.

##### 3.3.3.2 Grouping existing recipes

![Change a recipe's group](images/change_version_group.jpg)

To bring separate recipes together, a _Change version group_ button moves the recipe out of its
current timeline and into a different one. It opens a modal with two columns: the left shows the
current timeline's distribution chart and version list; the right shows a live preview of the
destination timeline after the recipe is inserted. Type any part of a recipe name to search for
a destination; results list recipes from other timelines with their member count. A
**Position** dropdown chooses exactly where the recipe lands (1 through N+1, where N is the
current member count), and the preview updates as you change it. Click **Move recipe** to apply.
If the recipe was the only member of its original timeline, that timeline is deleted
automatically; the recipe's own images and history are preserved.

---

### 3.4 Graph

Each recipe relates to your other recipes: which ones are close, how many settings differ
between them, and how you can trace the path from one to another. Two graph views show this,
and both share the same layout, sidebar, and node panel.

#### 3.4.1 Film simulation graph

In the **Recipes** section there is a **Graph** button that opens the film simulation
graph. This view shows all your recipes for a given film simulation as a connected map,
so you can see at a glance how similar or different they are from one another.

The graph picks the recipe you have shot with the most for that film simulation as the
**reference node** and places it at the centre. All other recipes radiate outward by how many
settings differ from the reference: the further a recipe sits from the centre, the more
settings differ. Recipes that are one or two changes away cluster close in; recipes with many
differences sit further out. The sensor a recipe is for counts as one of those differences, so
an identical look built for a different sensor sits one step out rather than on top of the
reference. Each node also shows its overall **closeness** to the reference as
a percentage inside the circle, a quick read on how alike the two look overall, which weighs how
much each setting differs and how much it matters rather than just counting the differences.

A **Film Simulation** dropdown in the left sidebar lets you switch to a different film
simulation without leaving the page.

Below it the sidebar lists every recipe in the graph, ordered by how many images you have
shot with each. Clicking a name does exactly what clicking its node does. A **Named
recipes only** switch above the list hides the recipes you have not named yet, which is
usually most of them; the reference recipe always stays, named or not. Your choice is
remembered, so it carries across the film-simulation graph, a recipe's own graph, and the
links that open either of them (the **Graph** tab and a recipe's **View in graph** button).

Below that switch is a **Sensor** filter: tick one or more sensors to build the graph from
only the recipes used on those camera generations, plus a **Not assigned** option for recipes
with no sensor set. The reference recipe always stays, whichever sensor you pick. This filter
is shared with the gallery and the recipe catalog and is remembered the same way, so the same
sensor selection follows you across all three and the links between them.

Most connections are drawn as solid lines, each carrying a small number: how many settings
differ between the two recipes it joins. A **dashed** line is a warning: it means the recipe
could not be placed on an exact path from the reference, so adding up the numbers along its
route will overstate how far it really is from the centre. Its ring position is still correct.

![Film simulation recipe graph](images/film_sim_recipe_graph.jpg)

##### 3.4.1.1 Exploring a node

Before you pick anything, the panel on the right shows the reference recipe on its own:
every setting, grouped into categories, with the film simulation and image count at the top.

Clicking any node fills that panel in with a comparison. The panel shows:

- **A similarity headline** showing the overall similarity as a percentage and a
  plain-language closeness word, with a breakdown into how alike the two recipes are on their
  core look (Identity) versus their secondary settings (Extras).
- **Every setting, with the changed ones highlighted.** A changed row shows both values
  inline, reference first and the compared recipe's value after the arrow. Unchanged rows
  stay in place but recede, so you can see the whole recipe and the differences at once.
  An **All properties / Only changes** switch narrows the list to just what differs. The
  sensor each recipe is for is shown as a row too, flagged as a change when the two recipes
  name different sensors.
- **Differences broken down by path** — if the selected recipe sits further out and there
  are intermediate recipes between it and the reference, the panel breaks the changes
  down hop by hop as a timeline, showing which settings shifted at each step along the
  route. A single hop skips this, since the list above already says everything.
- **Compare images** — a side-by-side image viewer that lets you look at photos from both
  recipes at the same time, so you can judge the visual difference rather than just the
  numerical one.

  ![Recipe image comparison](images/compare_recipe_images.jpg)

- A link to open the **recipe graph** for the selected recipe (see below).

#### 3.4.2 Recipe graph

Each recipe has its own graph, accessible from the recipe detail or from the node panel
described above. It works like the film simulation graph but with three differences:

1. **The reference is fixed.** The graph is always centred on the specific recipe you
   opened it from. It does not automatically pick the most-used recipe for a film
   simulation — it uses exactly the recipe you chose.

2. **No film simulation restriction.** Related recipes can use a different film
   simulation from the reference. If you have recipes with slightly different settings
   that happen to use different film simulations, they still appear as neighbours if they
   are close enough.

3. **A similarity floor applies.** Only recipes at least a certain similarity to the
   reference are shown (normally 80%). A **Show recipes** slider in the sidebar lets you
   raise or lower that floor: drag it up to focus on the closest handful, or down to pull
   in more distant relatives. This keeps the graph focused on genuinely nearby recipes
   rather than pulling in the entire collection.

Everything else works the same way: nodes radiate outward by how many settings differ, each
node shows its closeness to the reference, the sidebar lists the recipes in the graph (with
their closeness and the same Named recipes only switch and Sensor filter), and clicking a node fills in the same
panel with differences, path breakdown, image comparison, and the option to jump to that
recipe's own graph.

---

### 3.5 Collections

A **collection** is a named, ordered set of recipes. Collections are the third view of the
**Recipes** section, reached from the **Explorer / Graph / Collections** switch in the sidebar.

![Collections list](images/recipe_collections_listview_desktop.jpg)

The collections list shows one card per collection. Each card carries the collection's name, its
recipe count, and a visual cue: a mosaic of the best-rated images across the collection's recipes,
or — when none of those recipes has an imported image yet — a legend of their film-simulation
logos. The sidebar filters the list by collection name, by a recipe name the collection contains,
and by film simulation.

Use **New Collection** to create one: give it a name, search for recipes in the left panel and
**Add** them, then drag the rows in the right panel to set their order. A collection's name must be
unique (regardless of capitalisation).

![Creating a collection](images/recipe_collections_update_desktop.jpg)

Opening a collection shows its recipes in that order, each row carrying a **View recipe** link
to that recipe's detail page, with **Push all to camera**, **Edit
collection** and **Delete collection** actions. Deleting a collection removes only the grouping —
the recipes and their images are kept.

![Collection detail](images/recipe_collections_detailview_desktop.jpg)

**Push all to camera** writes the whole collection to the camera's custom slots in one pass: the
first recipe to C1, the second to C2, and so on. Clicking it reads the connected camera and opens a
modal showing the slots as they are now next to what they will become. If the collection has fewer
recipes than the camera has slots, the trailing slots are left untouched; if it has more, only the
first N fit and the rest are marked as not transferred. You can drag the rows to change which recipe
lands in which slot before starting.

![Push a collection to the camera](images/recipe_collection_push_all_camera.jpg)

The recipes are then written one at a time, in slot order, and each row is marked as it goes — sent,
sending, waiting, or failed — so a single recipe that fails to write does not stop the others, and
any failed recipe can be retried on its own. As with a single-recipe push, the write happens over
USB from the Filmcase host, or over WebUSB from your own browser, depending on how the camera
transport is configured.

![A collection transfer in progress](images/recipe_collection_push_all_camera_progress.jpg)

On a phone the list and detail adapt to a single column: the filters move behind a **Filters**
button, and a collection's actions dock to a bar at the bottom of the screen.

![Collections on a phone](images/recipe_collections_mobile.jpg)

---

## 4 Management Commands

Management commands are run from the terminal and handle tasks that don't belong in the
web interface (yet)— bulk imports, maintenance, and camera inspection.

### 4.1 Running commands

The project uses a virtualenv located at `.venv/`. To run any management command, prefix
it with `.venv/bin/python` instead of `python`:

```bash
.venv/bin/python manage.py <command> [args]
```

Alternatively, activate the virtualenv for your shell session first:

```bash
source .venv/bin/activate
python manage.py <command> [args]
```

---

### 4.2 Syncing the library

```
python manage.py sync_library
```

Scans all folders registered in the Library, finds JPEG files not yet in the catalog, imports
them, and takes out of the gallery any entry whose file has disappeared. This command is run
automatically by `make start` before the web server starts, so in normal use you do not need to
call it directly.

Removing an entry never deletes the photo file: it only removes Filmcase's record of it. A
photo you renamed or moved is recognised by its contents and keeps its rating and favourite
mark rather than being removed and re-imported.

If a registered folder is no longer present on disk, a warning is printed, **nothing is removed
from the gallery**, and the remaining folders are still scanned.

Three flags control removal (they are mutually exclusive):

| Flag | Effect |
|---|---|
| `--dry-run-prune` | List which entries would be removed, and remove none |
| `--force-prune` | Remove even when the mass-removal safety guard would stop it |
| `--no-prune` | Import only; never remove anything |

The safety guard stops a pass that would remove more than half of a folder's images and more
than twenty of them, since that usually means a drive is not mounted rather than that the
photos were deleted. See `docs/library_sync.md` for the full picture.

By default the sync leaves previously skipped or failed files alone until they change on disk.
`--retry-failed` examines every one of them again; use it after fixing whatever caused a batch of
failures. It is slow on a library carrying many ignored files, since re-examining them is the cost
the records avoid.

Behaviour depends on your install mode:

- **Lite install** (`USE_ASYNC_TASKS=False`): new images are processed in the foreground
  before the command exits.
- **Full install** (`USE_ASYNC_TASKS=True`): one Celery task is enqueued per new image and
  processed in parallel by the worker. The command exits as soon as all tasks are queued. If
  no Celery worker is reachable, the sync is skipped with a warning.

See [Library Sync](library_sync.md) for a detailed explanation of the sync algorithm.

---

### 4.3 Importing images

```
python manage.py process_images <folder>
```

Scans a folder for JPEG images taken with a Fujifilm camera and imports them into the
application, extracting recipe and EXIF data from each file.

Behaviour depends on your install mode:

- **Lite install** (`USE_ASYNC_TASKS=False`): images are processed one at a time in the
  foreground. The terminal blocks until all images are done.
- **Full install** (`USE_ASYNC_TASKS=True`): one Celery task is enqueued per image and
  processed in parallel by the worker (start it first with `make worker`).

Files that cannot produce a recipe are skipped, never aborting the run. That covers
images carrying no Fujifilm metadata, and images whose EXIF fails recipe validation,
such as a colour simulation whose Color the camera set rather than the user. In lite
mode the command reports how many were skipped; add `--verbosity 2` to list their
paths. In full install mode each skip is recorded as an `image.import.skipped` event
in the worker log, carrying the reason and the offending recipe field.

---

### 4.4 Rating images in bulk

```
python manage.py rate_images <folder> --rating=<value>
```

Applies a rating to every image in a folder. Useful when you have already curated a
selection of images outside the app (e.g. a folder of exports from your camera or editing
software) and want that rating reflected in the gallery without clicking through each image
individually.

`--rating` accepts any integer from 0 to `IMAGE_MAX_RATING` (default 5). Use `--rating=0`
to clear ratings in bulk.

Images are matched to your catalogue by reading their EXIF metadata — not by filename,
since export tools often rename files. The command tries a series of increasingly broad
strategies (date + filename, date + shutter counter, date + film simulation, etc.) until it
finds a unique match. If no match is found, the image is imported as a new entry and rated.
See [favorite_image_matching.md](favorite_image_matching.md) for the full matching logic.

---

### 4.5 Pre-generating thumbnails

```
python manage.py generate_thumbnails
```

Generates thumbnail cache for all images in the database. The web interface creates
thumbnails on demand, but running this command upfront means the gallery loads at full speed
from the first visit, with no on-the-fly resizing.

The same run can be triggered from the web app with the **Generate thumbnails** button on
**Settings > Preferences**, next to the thumbnail width setting. In async mode it queues the work
for the image worker (which must be running); in lite mode it runs the generation in the
background. It skips any thumbnail already cached, so it is safe to run again after an import.

---

### 4.6 Inspecting camera slots

```
python manage.py camera_info
python manage.py camera_info --slots
```

Connects to a Fujifilm camera over USB and reports its model, battery level, and firmware
version. Adding `--slots` also reads the contents of each custom slot (C1–C7), showing
what name and film simulation is currently saved in each one.

This is read-only — nothing on the camera is changed. Useful for checking the state of your
camera before or after pushing a recipe from the web interface.

---

### 4.7 Comparing recipes

```
python manage.py compare_recipes <id> [<id> ...]
```

Prints a side-by-side comparison of two or more recipes, showing every setting and how many
photos were shot with each one. Also shows a monthly breakdown of usage, which is useful for
understanding how a recipe evolved in your workflow over time.

Recipe IDs can be found in the URL when viewing an image in the web interface.

---

## 5 Using Filmcase on a phone or tablet

Everything in chapters 1 to 3 works from a phone or tablet as well as from a desktop: the web
app is responsive, so the layout adapts to a narrow screen without dropping any functionality.
Point your phone's browser at the same address the app is served from and you get a
touch-friendly version of the same pages. A few things change shape on small screens, described
below.

![Browsing recipes and images on a phone](images/mobile_browse.jpg)

### 5.1 Filters and navigation

The sidebars that sit alongside the content on a desktop — the gallery and explorer filters, and
the graph's controls — collapse into an **off-canvas drawer**. A **Filters** button in the bar at
the top of the page slides the drawer in over the content; a **Show recipes** button, the ✕, the
dimmed backdrop, or your browser's back gesture close it again. Filter rows and checkboxes are
enlarged so they are comfortable to tap.

The **Explorer / Graph / Collections** switch sits in that same top bar, next to the Filters button
(visible above, left), so it stays in one place across the recipe sections. The app's main sections
stay reachable from the hamburger menu in the header.

### 5.2 Browsing images and recipes

The gallery reflows into a compact, gap-free layout that fills the width of the screen (above,
right). The image and recipe **detail views** become a single scrolling column: the photo (or the
recipe's settings) fills the width, and the actions that sit in a side panel on a desktop move to a
sticky bar at the bottom of the screen. On the recipe detail view the **Actions** and
**Distribution** panels open from that bar as **bottom sheets**.

![The image detail view and the recipe detail's Actions sheet on a phone](images/mobile_detail_views.jpg)

In the single-image view the mid-screen previous/next arrows give way to a **swipe** left or right
across the photo, and long secondary blocks such as the full EXIF list start collapsed and expand
on tap. To enter multi-select mode without a mouse hover, **press and hold** a card; the selection
toolbar then docks to the bottom of the screen.

### 5.3 The graph and recipe cards

The graph keeps its canvas full-screen and stays interactive on touch: drag to pan, pinch to zoom,
and tap a node to open its comparison — reference versus selected recipe, with the changed settings
and the hop-by-hop breakdown — as a bottom sheet. Modals such as the recipe-card creator open as
full-height sheets too, so the whole form and its live preview fit the screen.

![The recipe graph comparison and the recipe-card creator on a phone](images/mobile_graph_and_card.jpg)

### 5.4 Settings

The Settings sub-sections (Library, Camera Diagnostics, Preferences, Logging, and any added
later) move into their own **Sections** drawer, opened from a button at the top of the page. The
list scales as more sections are added, rather than crowding a single row across the top.

On **Settings > Preferences**, the commonly-used settings are shown by default and the rarely-changed
ones (most of the camera timing and retry values, the recipe-similarity weights, the recipe-card
scrim opacities, the explorer and gallery page sizes, and the library prune-guard and sync-batch
values) are hidden. Tick **Show advanced settings** at the top to reveal them; the choice is saved with the rest
of your preferences, so it stays on until you turn it off.

On **Settings > Logging** you can read what the app has recorded, straight from the log files on
disk. The **Events** tab lists every published activity newest first, with a filter by event type
and a search across the keys and values; the **Errors** tab lists unhandled or logged exceptions,
each expandable to its full traceback. Both tabs load the most recent entries (how many is the
**Logging page size** setting on Preferences) and update live as new entries are written.
