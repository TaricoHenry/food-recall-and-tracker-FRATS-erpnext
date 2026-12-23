# User guide

The menu on the left is the same for everyone. Buttons appear only if your role allows the action.

## Warehouse staff

**Record a delivery.** Open Stock, choose Record a delivery. Type the supplier batch code exactly as printed, with any zeros in front. If fewer goods came than expected, enter both numbers. A product that needs an expiry date can be saved without one, but the batch is held until a manager adds it.

**Send stock to another location.** On Stock, choose Transfer beside the batch. The goods are "in transit" and nobody can sell them until the other location chooses Confirm arrival and enters what really came. Any difference goes to a manager.

**Correct a count.** Choose Adjust, enter the change (for example -3) and the reason. Nothing changes until a manager approves.

**Withhold damaged stock.** Choose Withhold and enter how many. The total stays the same and the available number falls.

**Flag a batch.** Choose Flag a batch and say what is wrong. The batch is blocked at every location at once and managers are told.

## Order staff

1. Orders, Add Sales Order. Choose the customer, location, delivery date and products, then Save.
2. Choose Submit to confirm. This reserves stock, earliest expiry first. If there is only part of what was asked, that part is reserved and the rest shows as unallocated. If there is none, the order stays a draft.
3. Choose Dispatch when goods leave. The right batches are filled in. Change the numbers if different batches are really sent.

**Needs other stock** means a reserved batch was held, recalled or expired. Choose Reallocate.

**Change quantity** lowers or raises a line. An order with a dispatch can't be cancelled; reduce it to what was sent. **Record return** puts returned goods in quarantine for a manager to decide.

## Recall officer

1. Trace a batch: search by supplier, product, SKU or batch code.
2. The page shows remaining stock, every customer supplied, open orders and all movements. Add notes as you investigate.
3. Choose Make recall report, check the draft, add notes if you need to, then Confirm report. A draft can't be confirmed if records changed since; make a new one.
4. Choose Export PDF. If anything is missing from the records, the report says Incomplete and lists what.

## Manager

The Dashboard lists what is waiting for you:

- **Held and recalled batches**: Decide confirms the recall or clears the batch. Clearing it needs evidence, such as a lab result.
- **Adjustments**: Approve or Reject.
- **Transfer differences**: Resolve as found, lost or damaged.
- **Batches missing an expiry date**: Correct dates.

A recalled batch can't move. On Stock, choose Remove to dispose of it or return it to the supplier. Reverse recall is on the batch's trace page and needs a review and a reason. The original recall stays in the history.

## Executive

Executives can see the dashboard, stock and reports, and can't change anything.

## Administrator

1. Users: add the person.
2. Roles at locations: give a role, at one location or all of them. Without this a person can't do anything.
3. System history shows who changed what. Refused requests shows what was denied. Nobody can edit either one.

## Reports

Open a report, set the filters, then use the menu with three dots and Export for CSV or Excel. The file says who made it, when, and with which filters.

There are twelve: stock by location, batch movements, deliveries received, products and suppliers, order status, dispatch history, reallocation list, expiry and corrections, adjustment history, recall history, system history and refused requests. You see the ones your role allows. Warehouse staff never see customer names.

## Signing in

Five wrong passwords lock the account for 15 minutes. ERPNext also locks the network address the attempts came from, so others in the same office may have to wait too. You are signed out after 20 minutes without activity.
