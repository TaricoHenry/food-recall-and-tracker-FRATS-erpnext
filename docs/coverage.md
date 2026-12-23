# Requirement coverage

All 96 functional requirements are built. The table says how each was checked. Automated tests are in `app/fdirt/tests`. "Browser check" means a scripted run through the real screens during the build; those scripts are not part of this folder.

## Course test cases

| Case | Tests | Result |
| --- | --- | --- |
| 1 Receiving, A to D | `TestCase1` | Pass |
| 2 Stock reconciliation | `test_tc2_stock_reconciles_with_movements` | Pass |
| 3 Flagging, A and B | `TestCase3` | Pass |
| 4 Order stock check, A to D | `TestCase4` | Pass |
| 5 Recall report, A to C | `TestCase5` | Pass |

## Quality requirements, measured 23 December 2026 on one Mac

| Requirement | Result |
| --- | --- |
| P1 95% of 100 requests under 2 s | 95th at 0.07 s, one at a time |
| P3 500-line PDF under 10 s | About 1 s to make the file |
| P4 70 people, under 1% failures | 0 of 1,658 failed in 45 s, slowest 0.56 s |
| Q1 Stock matches movements | 432 batch and location pairs, 0 differences after the load test |
| Clashing requests | 20 orders for the last 10 cases: one won. One dispatch sent 20 times: recorded once |
| Lock after 5 wrong passwords | Pass |

## Known gaps

- **TLS is not set up.** The build runs on plain HTTP on localhost. The encryption requirement is unmet until it sits behind HTTPS.
- **The long load test was not run.** The requirement speaks of hours; this ran for 45 seconds.
- **The load test skips nginx.** It calls the app server directly, on the same machine.
- **P2 and P5 were not measured as written.** Tracing took about 0.01 s on small histories. No 10 Mbps connection was tested.
- **Session expiry is set to 20 minutes** and the setting is tested, but nobody waited 21 minutes to see it happen.
- **Address lock.** ERPNext also locks the network address after five wrong passwords, which can hold up colleagues. It was left on because it is a security safeguard.
- **Exported CSV and Excel files hold the rows only.** Who made the report, when, and the filters show above it on screen and in the recall PDF (FR-085).
- **Only tested in Chrome.**

## Functional requirements

| ID | Requirement | Checked by |
| --- | --- | --- |
| FR-001 | Unique SKU | `test_fr001_006_duplicate_sku_is_refused_and_named` |
| FR-002 | Create a product | `test_fr002_product_has_four_fields_and_is_found` |
| FR-003 | Expiry-required flag | `test_fr019_003_undated_batch_of_dated_product_is_held_and_listed` |
| FR-004 | Create a supplier | `test_fr002_product_has_four_fields_and_is_found` |
| FR-005 | Permanent identifiers | `test_fr005_identifiers_do_not_change` |
| FR-006 | Refuse a duplicate SKU | `test_fr001_006_duplicate_sku_is_refused_and_named` |
| FR-007 | View and edit records | `test_fr007_009_only_managers_and_granted_editors_edit_records` |
| FR-008 | Keep linked records, allow inactive | `test_fr008_linked_records_are_kept_but_can_be_inactive` |
| FR-009 | Limit who edits records | `test_fr007_009_only_managers_and_granted_editors_edit_records` |
| FR-010 | Search products and suppliers | `test_fr002_product_has_four_fields_and_is_found` |
| FR-011 | Batch identity | `test_fr011_same_code_from_two_suppliers_is_two_batches`; `test_fr011_codes_differ_by_case_and_spaces` |
| FR-012 | Batch code kept as typed | `test_fr012_leading_zeros_are_kept` |
| FR-013 | Receipt details | `test_fr013_014_020_023_receipt_keeps_every_value` |
| FR-014 | Who recorded it | `test_fr013_014_020_023_receipt_keeps_every_value` |
| FR-015 | More than one receipt per batch | `TestCase1.test_a_same_warehouse` |
| FR-016 | Batch tied to one product | `test_fr016_batch_keeps_its_product` |
| FR-017 | No new batch on transfer | `TestCase1.test_a_same_warehouse` |
| FR-018 | Expiry and best-before dates | `test_fr013_014_020_023_receipt_keeps_every_value` |
| FR-019 | Hold when expiry is missing | `test_fr019_003_undated_batch_of_dated_product_is_held_and_listed`; `test_fr019_undated_product_is_not_held` |
| FR-020 | Record what really arrived | `test_fr013_014_020_023_receipt_keeps_every_value` |
| FR-021 | Refuse an incomplete receipt | `test_fr021_each_missing_field_is_named` |
| FR-022 | Refuse bad quantities | `test_fr022_bad_quantities_are_refused` |
| FR-023 | Receipt in the history | `test_fr013_014_020_023_receipt_keeps_every_value` |
| FR-024 | Stock by location | `test_fr024_025_views_by_place_and_product` |
| FR-025 | One batch in many places | `test_fr024_025_views_by_place_and_product` |
| FR-026 | Transfers by warehouse staff | `test_fr026_refuses_more_than_is_free` |
| FR-027 | Goods in transit | `test_fr027_028_in_transit_stock_is_not_available` |
| FR-028 | Only what arrived counts | `test_fr027_028_in_transit_stock_is_not_available` |
| FR-029 | Manager resolves differences | `test_fr029_every_discrepancy_outcome` |
| FR-030 | Manager approves adjustments | `test_fr030_036_only_a_manager_applies_it` |
| FR-031 | Original record kept | `test_fr031_never_below_zero` |
| FR-032 | Damaged stock withheld | `test_fr032_033_total_stays_available_falls` |
| FR-033 | Available falls when withheld | `test_fr032_033_total_stays_available_falls` |
| FR-034 | Moving held stock | `test_fr034_moving_held_stock_needs_a_manager_and_keeps_the_hold` |
| FR-035 | Releasing quarantine | `test_fr035_054_release_needs_manager_reason_and_evidence` |
| FR-036 | Adjust by a signed amount | `test_fr030_036_only_a_manager_applies_it` |
| FR-037 | Every movement recorded | `test_fr037_096_movements_can_not_be_changed` |
| FR-038 | Quantity calculated from movements | `test_tc2_stock_reconciles_with_movements` |
| FR-039 | Refuse more than there is | `test_fr026_refuses_more_than_is_free` |
| FR-040 | Same request counted once | `test_fr040_dispatch_sent_twice`; `test_fr040_repeats_are_recorded_once` |
| FR-041 | Full movement history | `test_fr073_to_078_trace` |
| FR-042 | Create a customer | Every order test creates one |
| FR-043 | Create an order | `test_missing_parts_are_named` |
| FR-044 | Line quantities | `test_fr044_046_056_status_follows_dispatches` |
| FR-045 | Unique order number | Order numbers come from one ERPNext series |
| FR-046 | Order status | `test_fr044_046_056_status_follows_dispatches` |
| FR-047 | Reserve on confirmation | `test_fr047_050_draft_reserves_nothing` |
| FR-048 | Reserve what is available | `TestCase4.test_a_not_enough_stock` |
| FR-049 | No double reservation | `test_fr049_one_orders_stock_is_not_anothers` |
| FR-050 | Reserving keeps stock on hand | `test_fr047_050_draft_reserves_nothing` |
| FR-051 | Release what is not used | `test_fr051_052_reduce_and_cancel_free_the_stock` |
| FR-052 | Cancel an untouched order | `test_fr051_052_reduce_and_cancel_free_the_stock` |
| FR-053 | Dispatches stay | `test_fr053_dispatches_stay` |
| FR-054 | Returns quarantined | `test_fr054_returned_stock_waits_for_a_manager`; `test_fr035_054_release_needs_manager_reason_and_evidence` |
| FR-055 | Search orders | `test_fr055_search_by_customer_number_status_and_date` |
| FR-056 | Dispatch against an order | `test_fr044_046_056_status_follows_dispatches` |
| FR-057 | Actual batch recorded | `test_fr057_another_batch_can_be_sent` |
| FR-058 | Check again at dispatch | `test_fr058_061_062_blocked_batches_name_the_cause` |
| FR-059 | Earliest expiry first | `test_fr059_earliest_expiry_then_received` |
| FR-060 | First in, first out when undated | `test_fr060_undated_goes_first_in_first_out` |
| FR-061 | Blocked batches not offered | `test_fr058_061_062_blocked_batches_name_the_cause` |
| FR-062 | Refuse past best before | `test_fr058_061_062_blocked_batches_name_the_cause` |
| FR-063 | Reallocation list | `test_fr063_reserved_batch_that_expires_goes_on_the_list` |
| FR-064 | Refuse too much | `test_bad_dispatch_requests` |
| FR-065 | Any staff member can flag | `test_fr065_every_staff_role_can_flag_but_not_executives` |
| FR-066 | Hold at every location | `TestCase3.test_a_valid_flag` |
| FR-067 | Refuse held and recalled batches | `test_fr058_061_062_blocked_batches_name_the_cause` |
| FR-068 | Who flagged and decided | `test_fr068_092_only_a_manager_decides` |
| FR-069 | Refuse an incomplete flag | `TestCase3.test_b_missing_location` |
| FR-070 | Pending attention when a hold fails | `test_fr070_a_failed_hold_is_pending_attention_and_still_blocked` |
| FR-071 | Reverse a recall | `test_fr071_reversal_is_a_separate_record` |
| FR-072 | Search four ways | `test_fr072_search_every_way` |
| FR-073 | Supplier, product and batch shown | `test_fr073_to_078_trace` |
| FR-074 | Batch history | `test_fr073_to_078_trace` |
| FR-075 | Customers supplied | `test_fr073_to_078_trace` |
| FR-076 | Outstanding orders | `test_fr073_to_078_trace` |
| FR-077 | Investigation notes | `test_fr073_to_078_trace` |
| FR-078 | Clear empty result | `test_fr073_to_078_trace` |
| FR-079 | Recall report | `TestCase5.test_a_complete_batch_and_pdf` |
| FR-080 | Outstanding orders kept apart | `TestCase5.test_a_complete_batch_and_pdf` |
| FR-081 | Review before confirming | `test_fr081_a_stale_draft_can_not_be_confirmed` |
| FR-082 | PDF | TestCase5.test_a_complete_batch_and_pdf; browser check |
| FR-083 | CSV | Browser check: CSV from all seven reports |
| FR-084 | Excel | Browser check: Excel from all seven reports |
| FR-085 | Who, when and criteria | Shown above each report, seen in the browser |
| FR-086 | Mark incomplete reports | `TestCase5.test_c_missing_movement_history` |
| FR-087 | Failed export says so | test_failed_export_says_so_and_saves_nothing; browser check |
| FR-088 | Roles | `test_fr088_a_role_counts_only_at_its_location` |
| FR-089 | Sign-in required | test_every_action_refuses_guests_and_changes_need_post; network check |
| FR-090 | Only what the role allows | `test_fr090_what_each_role_may_do` |
| FR-091 | Customers hidden from warehouse staff | `test_fr091_warehouse_staff_can_not_open_customers` |
| FR-092 | Manager-only decisions | `test_fr068_092_only_a_manager_decides` |
| FR-093 | Refusals explained and logged | `test_fr093_refusals_are_remembered` |
| FR-094 | Who changed what | `test_fr094_who_when_and_what` |
| FR-095 | Managers review history | `test_fr095_managers_see_their_own_location` |
| FR-096 | History can't be changed | `test_fr096_history_can_not_be_edited_or_deleted`; `test_fr037_096_movements_can_not_be_changed` |
