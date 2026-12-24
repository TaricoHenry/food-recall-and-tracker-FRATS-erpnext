# Requirement coverage

All 96 functional requirements and all nine use cases are built, and each has its own test. There are 284 automated tests in `app/fdirt/tests`, 51 browser steps in `browser/`, and a network load test in `scripts/`. The automated tests and browser steps also pass on a clean install.

## Course test cases

| Case | Tests | Result |
| --- | --- | --- |
| 1 Receiving, A to D | `TestCase1` | Pass |
| 2 Stock reconciliation | `test_tc2_stock_reconciles_with_movements` | Pass |
| 3 Flagging, A and B | `TestCase3` | Pass |
| 4 Order stock check, A to D | `TestCase4` | Pass |
| 5 Recall report, A to C | `TestCase5` | Pass |

## Quality requirements, measured 23 December 2026 on one Mac

| ID | Target | Result |
| --- | --- | --- |
| P1 | 10 people for 30 minutes: 95% under 2 s, none over 5 s | Pass. 0 of 9,576 requests failed, 95% under 0.13 s, slowest 0.33 s |
| P2 | 100 traces: 95% under 5 s, none over 10 s | Slowest 0.11 s, press to screen. The first run included batches with 500 dispatches: slowest 0.14 s |
| P3 | 15 PDF exports of 100, 250 and 500 lines under 10 s | Slowest 0.87 s, with 500 real dispatches |
| P4 | 70 people for 6 hours, under 1% failures | Not proven yet. The Mac went to sleep and cut the run off. Until then, 3.5 hours: 82,802 requests, 0 failed, slowest 2.37 s |
| P5 | Every function under 10 s at 10 Mbps, 5 runs | 255 steps, slowest 7.4 s, in Chrome slowed to 10 Mbps |
| S1, S2 | 20 bad batches: 40 allocations and 40 dispatches refused; 20 good ones allowed | 80 of 80 refused, stock unchanged, 20 of 20 allowed |
| S3 | Batch ID and status in every refusal | 80 of 80 |
| S4 | 15 recalls match a list worked out beforehand, within 5 s | 15 of 15 |
| S5 | Archived notes and reports stay readable | Every role that may archive, read back by administrator and manager |
| S6 | Other roles can't release quarantine | All six refused |
| SEC1 | Lock on the 5th wrong password for 15 minutes | Locked on the 5th try, still locked after 10 minutes, open after 16 |
| SEC2 | Signed out after 20 idle minutes | Two screens left alone for 21 minutes were signed out. A third, in use, was not |
| SEC3 | Every refusal stored | 16 refused over the network, 16 stored |
| SEC4 | 3 history entries can't be changed or deleted | 18 tries as Administrator, 6 of them straight in the database: all refused |
| SEC5 | TLS between browser and server | TLS 1.2 and 1.3 only. Plain HTTP is sent to HTTPS |
| Q1 | Stock matches independent sums in two warehouses | 200 random steps, 0 differences. After each load test, 0 differences (10,193 batch and location pairs after the longest) |
| Clashes | | 20 orders for the last 10 cases: one won. One dispatch sent 20 times: recorded once |

## Known limits

- **One computer.** The people in the load test were simulated on the same Mac as the server.
- **The certificate is for this computer.** For a real address, put in your own. See the technical notes.
- **Address lock.** ERPNext also locks the network address after five wrong passwords, which can hold up colleagues in the same office. It was left on because it is a safeguard.
- **Clearing the server's memory also clears a password lock.** Only someone with access to the server can do that.
- **15 or 10 minutes.** The SRS locks an account for 15 minutes but its test unlocks after 10. This build uses 15.
- **Only tested in Chrome.**

## Use cases

Each test signs in as the people in the use case. Names with `a1` are alternative flows in the SRS. Names with `table3_e2` are error flows in the design document's tables.

| ID | Use case | Tests | Names in `test_use_cases.py` |
| --- | --- | --- | --- |
| UC-01 | Manage products and suppliers | 5 | `main_create_change_and_find`, `a1_missing_information_is_named`, `a2_a_failed_save_keeps_the_old_record`, `a3_a_used_record_can_not_be_deleted`, `a4_duplicate_sku_shows_the_first_product` |
| UC-02 | Receive a delivery | 7 | `main_receive_a_new_and_then_a_known_batch`, `a1_table1_e1_missing_data_is_named`, `table1_e2_bad_quantities`, `table1_e3_no_expiry_date_is_saved_on_hold`, `table1_e4_a_short_delivery_counts_only_what_came`, `a2_a_repeated_delivery_is_questioned`, `a3_table1_e5_a_failed_save_adds_nothing` |
| UC-03 | Manage inventory | 9 | `main_view_transfer_adjust_isolate_and_review`, `a1_unknown_batch_or_place`, `a2_more_than_there_is_shows_both_figures`, `a3_a_missing_reason_is_asked_for`, `a4_a_transfer_difference_stays_open_for_a_manager`, `a5_an_adjustment_waits_for_approval`, `a6_stock_in_transit_can_not_be_sold`, `a7_quarantine_is_released_only_with_reason_and_evidence`, `failed_saves_keep_the_old_stock` |
| UC-04 | Customer orders | 10 | `main_draft_confirm_and_see_the_figures`, `a1_table2_e1_nothing_in_stock_is_refused_and_named`, `a2_table2_e2_missing_details_are_named`, `a3_table2_e7_dispatch_limits_later_changes`, `a4_table2_e5_a_draft_reserves_nothing`, `a5_table2_e3_part_of_a_line_is_reserved`, `a6_table2_e4_no_double_reservation`, `a7_a8_table2_e6_cancel_and_reduce_free_stock`, `a9_a_return_is_quarantined_for_a_manager`, `failed_confirmation_reserves_nothing` |
| UC-05 | Dispatch | 10 | `main_suggest_send_and_update_together`, `table3_e1_finished_and_cancelled_orders_are_refused`, `a1_a_missing_batch_makes_no_false_link`, `a2_a5_table3_e2_blocked_batches_are_named_with_the_cause`, `a3_a8_table3_e4_a_shortage_is_shown_and_the_rest_may_go`, `a4_undated_products_are_suggested_first_in_first_out`, `a6_table3_e3_an_unusable_reservation_is_flagged_and_replaced`, `a7_a_partial_dispatch_keeps_the_balance`, `table3_e5_the_same_dispatch_twice_counts_once`, `table3_e6_a_failure_at_any_step_undoes_all_of_it` |
| UC-06 | Flag and recall a batch | 10 | `main_flag_review_and_confirm`, `a1_table4_e1_no_batch_no_flag`, `a2_a5_table4_e2_missing_batch_place_or_reason`, `a3_a4_table4_e3_a_failed_hold_is_not_called_complete`, `table4_e4_a_failed_flag_claims_nothing`, `a6_table5_e1_no_authority_no_decision`, `table6_e2_a_decision_needs_a_reason`, `table6_e3_clearing_frees_only_eligible_stock`, `a7_table6_e4_a_reversal_is_its_own_record`, `table6_e5_a_failed_decision_leaves_the_batch_on_hold` |
| UC-07 | Trace a batch | 5 | `main_everything_about_one_batch`, `a1_table5_e1_no_match`, `table5_e2_never_dispatched_still_shows_stock`, `a2_table5_e3_missing_links_are_named`, `table5_e4_customer_details_are_concealed` |
| UC-08 | Recall report | 7 | `main_review_note_confirm_and_export`, `a1_a4_table7_e1_missing_data_marks_it_incomplete`, `table7_e2_a_report_that_no_longer_matches_can_not_be_confirmed`, `a2_a6_table7_e3_a_failed_report_is_not_claimed`, `a3_a5_table7_e4_a_failed_export_can_be_tried_again`, `a7_waiting_orders_are_listed_apart`, `only_some_roles_make_and_see_reports` |
| UC-09 | Access and history | 7 | `main_work_is_recorded_and_reviewed`, `a1_no_sign_in_no_access`, `a2_unauthorised_access_shows_a_message`, `a3_customer_records_are_closed_to_warehouse_staff`, `a4_no_history_no_change`, `a5_history_can_not_be_changed_or_deleted`, `unreadable_history_is_an_error_not_an_empty_list` |

Business rules BR-01 and BR-02 and features PF11 and PF14 have their own tests in the same file.

## Functional requirements

Each test is in `test_requirements.py` and checks the acceptance criterion. More edge cases are in the other files.

| ID | Requirement | Test |
| --- | --- | --- |
| FR-001 | Unique SKU | `test_fr001_two_products_can_not_share_a_sku` |
| FR-002 | Create a product | `test_fr002_product_with_all_four_fields_is_found` |
| FR-003 | Expiry-required flag | `test_fr003_dated_and_undated_products_are_treated_differently` |
| FR-004 | Create a supplier | `test_fr004_saved_supplier_is_found_and_can_be_received_from` |
| FR-005 | Permanent identifiers | `test_fr005_identifiers_stay_after_edits` |
| FR-006 | Refuse a duplicate SKU | `test_fr006_duplicate_sku_shows_the_existing_product` |
| FR-007 | View and edit records | `test_fr007_updated_values_show_next_time` |
| FR-008 | Keep linked records, allow inactive | `test_fr008_linked_records_become_inactive_but_stay_in_history` |
| FR-009 | Limit who edits records | `test_fr009_only_designated_roles_create_and_change_records` |
| FR-010 | Search products and suppliers | `test_fr010_part_of_a_sku_or_name_finds_records` |
| FR-011 | Batch identity | `test_fr011_the_same_code_from_two_suppliers_is_two_batches` |
| FR-012 | Batch code kept as typed | `test_fr012_00742_stays_00742` |
| FR-013 | Receipt details | `test_fr013_every_value_shows_when_the_receipt_is_opened` |
| FR-014 | Who recorded it | `test_fr014_receipts_and_movements_name_their_user` |
| FR-015 | More than one receipt per batch | `test_fr015_a_second_delivery_adds_to_the_batch` |
| FR-016 | Batch tied to one product | `test_fr016_one_product_for_a_batch_and_many_batches_for_a_product` |
| FR-017 | No new batch on transfer | `test_fr017_transfers_and_splits_keep_one_batch_record` |
| FR-018 | Expiry and best-before dates | `test_fr018_expiry_and_best_before_are_kept_apart` |
| FR-019 | Hold when expiry is missing | `test_fr019_missing_expiry_holds_the_batch_and_lists_it` |
| FR-020 | Record what really arrived | `test_fr020_eight_of_ten_is_eight_in_stock_and_two_noted` |
| FR-021 | Refuse an incomplete receipt | `test_fr021_a_missing_detail_stops_the_save_and_is_named` |
| FR-022 | Refuse bad quantities | `test_fr022_zero_negative_and_text_are_refused` |
| FR-023 | Receipt in the history | `test_fr023_the_history_shows_one_receipt_for_the_quantity` |
| FR-024 | Stock by location | `test_fr024_location_total_is_the_sum_of_its_batches` |
| FR-025 | One batch in many places | `test_fr025_a_split_batch_shows_each_place_and_the_total` |
| FR-026 | Transfers by warehouse staff | `test_fr026_warehouse_staff_transfer_without_approval` |
| FR-027 | Goods in transit | `test_fr027_ten_sent_leaves_the_source_and_arrives_only_when_received` |
| FR-028 | Only what arrived counts | `test_fr028_confirming_eight_of_ten_makes_eight_available` |
| FR-029 | Manager resolves differences | `test_fr029_only_a_manager_with_a_reason_closes_a_difference` |
| FR-030 | Manager approves adjustments | `test_fr030_adjustment_waits_and_then_has_all_seven_values` |
| FR-031 | Original record kept | `test_fr031_the_original_and_the_correction_are_both_in_the_history` |
| FR-032 | Damaged stock withheld | `test_fr032_damaged_stock_stays_visible_and_its_end_is_recorded` |
| FR-033 | Available falls when withheld | `test_fr033_withholding_five_lowers_available_by_five_only` |
| FR-034 | Moving held stock | `test_fr034_held_stock_needs_authority_and_recalled_stock_does_not_move` |
| FR-035 | Releasing quarantine | `test_fr035_release_needs_authority_reason_evidence_and_no_active_hold` |
| FR-036 | Adjust by a signed amount | `test_fr036_minus_three_with_a_reason_takes_three_off_that_place` |
| FR-037 | Every movement recorded | `test_fr037_every_value_shows_for_every_kind_of_movement` |
| FR-038 | Quantity calculated from movements | `test_fr038_the_quantity_shown_equals_the_sum_by_hand` |
| FR-039 | Refuse more than there is | `test_fr039_no_movement_may_pass_below_zero` |
| FR-040 | Same request counted once | `test_fr040_the_same_request_twice_is_recorded_once_and_says_so` |
| FR-041 | Full movement history | `test_fr041_the_history_is_oldest_first` |
| FR-042 | Create a customer | `test_fr042_saved_customer_is_found_with_contact_and_delivery_details` |
| FR-043 | Create an order | `test_fr043_an_order_keeps_its_five_parts` |
| FR-044 | Line quantities | `test_fr044_six_of_ten_dispatched_shows_six_and_four` |
| FR-045 | Unique order number | `test_fr045_every_order_has_its_own_number` |
| FR-046 | Order status | `test_fr046_the_status_follows_the_dispatches` |
| FR-047 | Reserve on confirmation | `test_fr047_confirming_reserves_and_a_draft_does_not` |
| FR-048 | Reserve what is available | `test_fr048_ten_against_six_reserves_six_and_shows_four` |
| FR-049 | No double reservation | `test_fr049_reserved_stock_is_not_reserved_again` |
| FR-050 | Reserving keeps stock on hand | `test_fr050_only_a_dispatch_lowers_the_stock_on_hand` |
| FR-051 | Release what is not used | `test_fr051_a_smaller_or_cancelled_order_gives_stock_back` |
| FR-052 | Cancel an untouched order | `test_fr052_an_untouched_order_can_be_cancelled_a_dispatched_one_can_not` |
| FR-053 | Dispatches stay | `test_fr053_a_completed_dispatch_can_not_be_changed_or_removed` |
| FR-054 | Returns quarantined | `test_fr054_returned_stock_waits_for_a_manager` |
| FR-055 | Search orders | `test_fr055_four_searches_find_the_order` |
| FR-056 | Dispatch against an order | `test_fr056_dispatch_is_only_for_open_orders` |
| FR-057 | Actual batch recorded | `test_fr057_the_batch_really_sent_is_the_one_saved` |
| FR-058 | Check again at dispatch | `test_fr058_a_batch_withheld_after_reserving_is_refused_at_dispatch` |
| FR-059 | Earliest expiry first | `test_fr059_earliest_expiry_then_earliest_received` |
| FR-060 | First in, first out when undated | `test_fr060_undated_products_go_first_in_first_out` |
| FR-061 | Blocked batches not offered | `test_fr061_expired_held_and_recalled_batches_are_never_used` |
| FR-062 | Refuse past best before | `test_fr062_the_date_that_blocks_is_named` |
| FR-063 | Reallocation list | `test_fr063_a_reserved_batch_that_passes_its_date_is_listed` |
| FR-064 | Refuse too much | `test_fr064_six_from_five_is_refused_and_five_may_go` |
| FR-065 | Any staff member can flag | `test_fr065_staff_without_manager_rights_can_flag` |
| FR-066 | Hold at every location | `test_fr066_both_locations_are_held_at_once` |
| FR-067 | Refuse held and recalled batches | `test_fr067_every_attempt_on_a_held_batch_is_refused` |
| FR-068 | Who flagged and decided | `test_fr068_the_batch_shows_who_flagged_who_decided_and_where` |
| FR-069 | Refuse an incomplete flag | `test_fr069_a_flag_without_batch_place_or_reason_is_refused` |
| FR-070 | Pending attention when a hold fails | `test_fr070_a_hold_that_fails_somewhere_is_pending_attention` |
| FR-071 | Reverse a recall | `test_fr071_reversal_needs_authority_and_keeps_the_recall` |
| FR-072 | Search four ways | `test_fr072_supplier_product_or_code_finds_the_batch` |
| FR-073 | Supplier, product and batch shown | `test_fr073_supplier_product_batch_and_stock_with_status` |
| FR-074 | Batch history | `test_fr074_every_movement_in_date_order` |
| FR-075 | Customers supplied | `test_fr075_three_customers_with_correct_details` |
| FR-076 | Outstanding orders | `test_fr076_a_reservation_does_not_count_as_supplied` |
| FR-077 | Investigation notes | `test_fr077_a_note_shows_the_next_time` |
| FR-078 | Clear empty result | `test_fr078_nothing_dispatched_is_an_empty_list_with_the_held_stock` |
| FR-079 | Recall report | `test_fr079_the_report_has_every_part` |
| FR-080 | Outstanding orders kept apart | `test_fr080_outstanding_orders_have_their_own_place` |
| FR-081 | Review before confirming | `test_fr081_a_report_is_a_draft_until_it_matches_and_is_confirmed` |
| FR-082 | PDF | `test_fr082_the_pdf_opens_and_holds_the_report` |
| FR-083 | CSV | `test_fr083_every_other_report_exports_as_csv` |
| FR-084 | Excel | `test_fr084_every_other_report_exports_as_excel` |
| FR-085 | Who, when and criteria | `test_fr085_who_when_and_how_are_kept` |
| FR-086 | Mark incomplete reports | `test_fr086_a_missing_link_marks_the_report_incomplete` |
| FR-087 | Failed export says so | `test_fr087_a_failed_export_gives_an_error_and_no_file` |
| FR-088 | Roles | `test_fr088_every_role_can_be_given_at_a_location` |
| FR-089 | Sign-in required | `test_fr089_nothing_works_without_signing_in` |
| FR-090 | Only what the role allows | `test_fr090_actions_outside_a_role_are_refused` |
| FR-091 | Customers hidden from warehouse staff | `test_fr091_warehouse_staff_never_get_customer_details` |
| FR-092 | Manager-only decisions | `test_fr092_only_a_manager_makes_the_protected_decisions` |
| FR-093 | Refusals explained and logged | `test_fr090_093_refused_before_anything_is_looked_up` |
| FR-094 | Who changed what | `test_fr094_old_and_new_phone_numbers_are_both_kept` |
| FR-095 | Managers review history | `test_fr095_a_manager_reviews_everything_for_their_location` |
| FR-096 | History can't be changed | `test_fr096_no_role_can_change_or_delete_history` |
