# Projects and bills of materials

A project brings the build plan, physical parts, notes, files and model revisions together.

## Create and maintain a project

1. Open **Projects → New project**.
2. Enter a name, summary, status and other useful details, then save.
3. Optionally set a **Priority** from **P1 (highest)** to **P5 (lowest)** and a **Deadline**.
4. Open the project card to view its workspace.
5. Use **Edit** for description, build notes, dates, priority, deadline, tags and reference URL.
6. Use **Cover** and **＋ Photo** to document the build.

Priority and deadline are independent. A low-priority project can still rise to the top of the **Attention** sort when its deadline becomes urgent; MakerVault does not silently rewrite the priority you chose.

Deadline highlighting is calculated from the current date for open projects:

- **Due within 7 days** is approaching.
- **Due within 3 days** is due soon.
- **Due today** receives a stronger warning.
- A date in the past is **Overdue**.
- Completed and archived projects keep their recorded deadline but are no longer treated as overdue.

The Projects toolbar can filter by status, priority and deadline state, and can sort by attention, priority, deadline, status, recent updates or name. Use **Clear filters** to return to the default Attention view. The Dashboard also shows up to five projects needing attention, ranked by deadline urgency and then priority.

Open projects also provide a **✓ Completed** action. It marks the project Complete and records today's date when no completion date has already been set. Setting or changing the **Completed** date in Edit also marks a non-archived project Complete automatically.

Projects can be deleted from the project workspace when your account has delete permission. MakerVault asks for confirmation first; related records follow their existing retention/detachment rules rather than being silently rewritten.

Keep notes actionable: wiring changes, firmware settings, assembly decisions and remaining work are useful when returning to a project months later.

## Create the bill of materials

A bill of materials (BOM) is the list of parts needed to build the project.

1. Add a BOM line in the project's BOM section.
2. Select a catalogue board/component, or enter a custom item for something outside the catalogue.
3. Enter the required quantity and unit cost where known.
4. Save and review the requirement before allocating stock.

A custom BOM line is a planning entry; it does not create a matching catalogue or inventory item automatically. Missing prices make cost totals incomplete rather than proving the build is free.

## Allocate stock

Use the line's allocation controls to select compatible inventory and reserve the quantity required. One inventory lot can serve several BOM lines/projects within its available quantity, provided project assignments and other validation rules allow it.

For example, a lot of ten connectors can reserve four for one build and two for another, leaving four free. The original quantity stays ten. Release a reservation when the plan changes.

Do not force a lower inventory quantity to make an allocation disappear. Release or correct the allocation first. Likewise, allocation does not automatically deduct stock when a project is completed; update actual inventory deliberately to reflect what happened.

## Files and repositories

Use **＋ File** to upload a project asset. Use **Upload new version** when revising an existing asset. Read confirmation text before removing a file; removing a stored asset is different from detaching a project association in Files.

Use **＋ Repository** for a Git repository URL and its relevant context. MakerVault stores a reference to that repository. It does not mirror commits, fetch source code or protect you from the remote repository being deleted.

## Costs

Project views combine relevant purchase-cost and BOM information. Treat these as recorded planning/stock figures. They are not a full accounting ledger, exchange-rate calculation or automatically reconciled invoice total. Avoid counting the same purchase twice when interpreting separate cost summaries.


## Clone a project or reuse a template

From an open project, choose **Clone project**, review its details and BOM, and give the copy a name. It starts in **Planning** with no start, due or completion dates. Existing stock and stock allocations stay with the original. To copy a cover, gallery image or current project file, select it explicitly. Copies use your storage quota and are independent of the original. File history, generated G-code, linked repositories and related print records are not copied.

Choose **Save as template** in a project to keep either its project details and BOM or its BOM alone. To start without a source project, open **Project templates** from the Projects toolbar and choose **New project template** or **New BOM template**. Add and edit requirements using the same fields as the project BOM. Templates are private to your account; editing or deleting one does not change projects already made from it.

- **Project templates** create a new Planning project.
- **BOM templates** append requirements to a project you choose. They do not combine or replace its existing BOM rows.
- The preview shows current available stock for catalogue requirements counted as items. This is a guide, not a reservation. Confirm or allocate stock separately in the project BOM.
- If a catalogue part is no longer available to the template, edit the template before applying it. Templates do not contain project files or reserve stock.

## Substitute a BOM requirement using available stock

Open a board or component requirement measured in **item** units and select **Find alternatives**. MakerVault compares known catalogue fields and shows available quantity and location from your inventory. It excludes known mismatches. **Catalogue fields match** describes the recorded fields, not proven electrical equivalence. **Needs review** identifies missing evidence. Check the datasheet and intended use before replacing a part.

Select **Review replacement**, confirm the change and, where needed, acknowledge the missing evidence. Release any existing allocations on that line first. MakerVault records the original requirement and keeps allocation history. It keeps the required quantity, unit and notes, clears the old part label and estimated unit cost, and does not reserve any stock. Use the normal **Allocate** action afterwards if required.
