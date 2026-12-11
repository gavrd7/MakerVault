# Physical inventory

**Goal:** record the actual items you own and their location, condition and project commitments.

## Add an item

1. Open **Inventory → Add item**.
2. Choose the category and the matching board/component record where relevant.
3. Enter a quantity, status/condition and location.
4. Add supplier, purchase price, identifiers and notes if useful.
5. Leave the inventory ID blank for automatic generation and save.
6. Open the saved row and check the details.

Generated prefixes include `MCU` for boards, `CMP` for components, `AST` for tools/assets, `PRT` for printed parts and `OTH` for other items. You do not need to maintain a separate numbering spreadsheet.

A quantity row is useful for interchangeable parts stored together. Use separate records when items need distinct locations, condition, purchase details or individual tracking.

## Edit and move stock

Edit supported table cells directly or open the record and choose **Edit**. Change the location when you move it physically. Use a consistent location scheme such as `Cabinet 1 / Drawer B3`, rather than several spellings of the same drawer.

Lifecycle history records changes and the responsible user. Check it when a quantity, location, status or project assignment differs from what you expected.

## Understand reserved stock

| Quantity | Meaning |
| --- | --- |
| Total | Units recorded on the inventory item |
| Allocated | Units reserved against project BOM lines |
| Free / unallocated | Units available to allocate elsewhere |

Assigning an inventory item to a project and allocating a quantity to a BOM are related but different actions. A BOM allocation records the precise amount reserved for a requirement. Use it when you need stock coverage across builds.

MakerVault blocks over-allocation, quantity reductions below existing allocations and incompatible status/project changes. Resolve the allocation before changing the underlying inventory record.

## Release or delete

Open the record and use **Release from allocation** when available. Choose the specific project/BOM allocation to release; this does not delete the stock.

To delete an inventory row, release all BOM allocations first and use **Delete** if your account has that permission. Deletion removes the record; use a suitable lifecycle status instead when you want to retain a history of a retired or unavailable item.

[Projects and BOMs →](projects.md)

## Track incoming purchases

Open **Incoming stock** from Inventory. Create an order with the supplier, reference, currency, order date, expected date, and any shipping, tax or fees. Enter the ordered item count and unit price on each line. An optional project or BOM link is for planning only: it does not reserve stock or change the project’s requirements.

Open the order and choose **Mark as received** on the relevant line when items arrive. Enter the quantity that actually arrived. Choose **Inventory** to create one new record per physical item. You can leave the storage location blank and add it later, or choose eligible grouped stock to add the quantity to that existing record. Serialised and individually tracked items stay separate. Prices are recorded on the order with four decimal places; individual inventory records use their normal two-decimal price. Receiving in several batches keeps the rest of the order incoming until it is received or cancelled.

**Mark order as received** opens the receipt form for each outstanding line in turn; each receipt still needs confirmation. You can stop between lines without undoing confirmed receipts. **Mark as cancelled** on a line or **Mark order as cancelled** in the footer cancels only the selected unreceived balance. Already received stock and receipt history stay intact. Use **Receive** or **Cancel** on an order in the Incoming stock list to open the same guided receipt or cancellation confirmation. To record a supplier return, use **Return** next to the corresponding receipt item. Only unreturned stock that is still available and unallocated can be removed. A return does not reopen the incoming balance; record a replacement as a separate order when appropriate.

From an order's **Review** screen, **Upload invoice** saves a PDF or image to your private Files and links it to the order. By default it is a standalone file. For an order linked to a project, tick **Also save under the linked project** to file it there. Replacing or unlinking the invoice does not delete earlier uploads from Files.

Incoming totals stay separate from physical and allocated stock. Review the received records in Inventory and allocate them to a project only when needed.

Enter a courier and tracking number on the order if available. For supported couriers, **Open courier tracking** opens their official site; you may need to paste the saved number there. Other courier names and references can be recorded without a link. MakerVault does not contact couriers in the background.
