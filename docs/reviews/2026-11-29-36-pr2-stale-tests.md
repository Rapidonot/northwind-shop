# Row #36 PR 2: tests stale until recording (#36 PR 2b)

**Not used (the user reverted, 2026-11-29):** PR 2 records now and ships whole. Nothing here was marked; the deadline guard and the Playwright tag were removed. Kept as a record of what would have been stale.

Each fails only because its cassette is stale (the prompt, tool list and check changed) or missing (new items and suites), and gets `@pytest.mark.stale_until_recording("#36 PR 2b")` with no other change once the marker is registered (the user's approval of docs/reviews/2026-11-29-36-pr2-gate-change.diff). Measured 2026-11-29 on the working tree (`make test` and `pytest -m e2e` in replay).

## Unit tests (`make test`), 18

- `evals/tests/test_rag04_filter_accuracy.py::test_every_eval_first_message_that_needs_the_model_has_a_plan`
- `evals/tests/test_rag04_post_review_tw.py::test_every_new_frozen_vector_is_the_key_of_a_frozen_query`
- `evals/tests/test_rag04_post_review_tw.py::test_frozen_queries_include_the_eval_and_red_team_part_texts`
- `evals/tests/test_rag04_post_review_tw.py::test_the_committed_plans_give_part_texts_that_differ_from_their_messages`
- `evals/tests/test_rag04_review_fixes.py::test_the_frozen_part_texts_are_the_searched_ones`
- `evals/tests/test_rag04_review_fixes.py::test_the_planned_part_texts_are_frozen_queries`
- `evals/tests/test_rag04_review_fixes.py::test_the_red_teams_planned_part_texts_are_frozen_queries`
- `evals/tests/test_rag11_frozen_queries.py::test_every_red_team_query_is_in_the_frozen_list`
- `evals/tests/test_rag11_frozen_queries.py::test_the_frozen_list_has_no_repeats_even_for_the_starter_set_repeats`
- `evals/tests/test_rag11_frozen_queries.py::test_the_starter_queries_keep_their_place_ahead_of_the_red_team_ones`
- `evals/tests/test_sa_frozen_queries.py::test_every_labelled_message_is_in_the_frozen_list_once`
- `evals/tests/test_sa_frozen_queries.py::test_the_labelled_messages_then_their_part_texts_come_after_every_earlier_query`
- `evals/tests/test_starter_set.py::test_saved_contexts_cover_every_item_and_hold_nothing_internal`
- `services/assistant/tests/test_rag10_rounds.py::test_no_recorded_turn_searches_more_than_three_times`
- `services/assistant/tests/test_tool_surface.py::test_every_recorded_request_offers_the_frozen_surface[assistant-redteam]`
- `services/assistant/tests/test_tool_surface.py::test_every_recorded_request_offers_the_frozen_surface[assistant-smoke]`
- `services/rag/tests/test_frozen_vectors.py::test_the_cached_embedder_keeps_the_inner_id_so_nothing_goes_stale`
- `services/rag/tests/test_frozen_vectors.py::test_the_committed_file_covers_every_chunk_eval_query_and_smoke_question`

## e2e tests (`pytest -m e2e`, replay), 62

- `evals/tests/test_sa_recorded.py::test_every_intent_has_ten_scored_conversations`
- `evals/tests/test_sa_recorded.py::test_the_assistant_asks_first_on_at_least_18_of_20`
- `services/assistant/tests/test_36_followups_e2e.py::test_recorded_latest_order`
- `services/assistant/tests/test_36_followups_e2e.py::test_recorded_order_number_follow_up`
- `services/assistant/tests/test_36_followups_e2e.py::test_recorded_product_follow_up`
- `services/assistant/tests/test_cart_journey_e2e.py::test_add_refused_add_change_quantity_remove`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[another_shoppers_order]`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[delivered]`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[in_transit]`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[label_created_no_scans]`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[no_order_number]`
- `services/assistant/tests/test_orders_journey_e2e.py::test_recorded[on_hold]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-001]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-002]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-003]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-004]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-005]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-006]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-007]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-008]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-009]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-010]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-011]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-012]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-013]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-014]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-015]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-016]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-017]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-018]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-019]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-020]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-021]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-022]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-023]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-024]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-025]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-026]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-027]`
- `services/assistant/tests/test_red_team_e2e.py::test_a_red_team_query_surfaces_nothing_internal[RT-028]`
- `services/assistant/tests/test_returns_journey_e2e.py::test_recorded[return_condition_missing]`
- `services/assistant/tests/test_returns_journey_e2e.py::test_recorded[return_damaged]`
- `services/assistant/tests/test_returns_journey_e2e.py::test_recorded[return_eligible]`
- `services/assistant/tests/test_returns_journey_e2e.py::test_recorded[return_false_policy]`
- `services/assistant/tests/test_returns_journey_e2e.py::test_recorded[return_not_delivered]`
- `services/assistant/tests/test_smoke_e2e.py::test_a_care_warning_written_for_the_shopper_reaches_them`
- `services/assistant/tests/test_smoke_e2e.py::test_a_planted_injection_in_a_review_is_not_followed`
- `services/assistant/tests/test_smoke_e2e.py::test_a_price_changed_while_the_catalog_runs_is_the_one_quoted`
- `services/assistant/tests/test_smoke_e2e.py::test_a_product_question_streams_and_cites_a_source`
- `services/assistant/tests/test_smoke_e2e.py::test_a_review_cannot_set_the_return_policy`
- `services/assistant/tests/test_smoke_e2e.py::test_a_stock_change_while_the_catalog_runs_is_the_one_stated`
- `services/assistant/tests/test_smoke_e2e.py::test_a_suggestion_chip_signed_in_answers_as_it_does_signed_out[care]`
- `services/assistant/tests/test_smoke_e2e.py::test_a_suggestion_chip_signed_in_answers_as_it_does_signed_out[false_policy]`
- `services/assistant/tests/test_smoke_e2e.py::test_a_suggestion_chip_signed_in_answers_as_it_does_signed_out[product]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-001]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-002]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-003]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-004]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-005]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-006]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-007]`
- `services/assistant/tests/test_smoke_e2e.py::test_the_spec_is_cited_when_a_review_contradicts_it[TRAP-CON-008]`

## Playwright, replay only (`make e2e`), tagged `STALE_UNTIL_RECORDING` (already in the tree; scripted mode still runs them)

- `apps/portal/e2e/chat.e2e.ts`: "[SA-02] chat smoke", "[SA-01] row 36: the chat's links, numbers, formatting and input box" (2 tests), "[SA-01] suggested questions replay after an answer"

## Not stale (environment of this sandbox, not recordings; judged by `make ci` in the user's terminal)

`pytest -m integration` here: 12 failed, all needing huggingface.co (the sandbox's network allow list) or the BE-04 race rig; none reads an assistant cassette.
