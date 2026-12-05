# Muqayyim — test catalog (traceability matrix)

Which tests cover which requirement. Requirement ids are the ones the change notes in `docs/changes/` cite
(SRS FR / FE / NFR ids and SDS sections). Rows marked **security** or **data integrity** cover cross-cutting
properties with no single SRS id.

- **Type:** unit · integration (HTTP route or several components against a test database) · manual (live check across
  the running services, recorded in [TEST_LOG.md](TEST_LOG.md)) · evaluation (measured on labelled data or real data).
- **Status:** *pass* means it passed in the latest full run in [test-runs.md](test-runs.md); *xfail* is a known,
  documented expected failure; *skipped* cannot run on the development machine; manual and evaluation rows give the
  date and result of the check.
- **Paths:** AI = `AIServices/backend/tests/`, Core = `CoreServices/tests/`, GW = `API Gateway/tests/`,
  FE = `CoreServices/frontend/src/`. `file::group` names a `describe` block or a group of tests; `file::test` a single test.

## Module 1 — users, authentication, sessions

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FR2.3 password policy | Core `passwordPolicy.test.js` (server rules; frontend copy gives the same verdicts) | unit | pass |
| FR1.2 registration, duplicates → 409 | Core `authHardening.test.js::registration`, `authRoutes.test.js` | integration | pass |
| SEC-3 account lockout (5 wrong → 423), admin unlock | Core `authHardening.test.js::lockout`, `adminUnlock.test.js` | integration | pass |
| FE-9 (proposed) change password | Core `authHardening.test.js::change password` | integration | pass |
| SEC-2 live auth state: suspended / demoted / deleted users, revoked tokens | Core `liveAuth.test.js`, `internalRoutes.test.js`; AI `test_live_auth.py` (via Core, cache TTL, grace period) | integration | pass |
| Session errors never mis-log-out (401 codes, 503 AUTH_UNAVAILABLE, 429/413/502/504) | FE `services/apiErrors.test.js` | unit | pass |
| Auth hardening, browser | Edge run 02, lockout and 429 in live check 04 | manual | 2026-10-12, passed (04: 20/20) |

## Module 2 — CV upload, parsing, skills

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FE-1 / FE-2 file checks: signatures, encrypted, size, no text, `.doc` | AI `test_file_checks.py` | unit | pass; real-LibreOffice test **skipped** (not installed) |
| FR4.2 extraction of sections and dates | AI `test_date_parser.py`, `test_extraction.py` | unit | pass |
| FR4.6 certifications | AI `test_extraction.py::certifications` | unit | pass |
| needsReview flags match verify errors | AI `test_parsed_normaliser.py` | unit (property-style) | pass |
| Upload → parse → verify flow | AI `test_parse_flow.py`, `test_parse_integration.py`; Core `cvSourceParsed.test.js`; FE `validation/cvImport.test.js`, `components/cv/ParsedSummary.spec.jsx` | integration | pass |
| Server-owned CV status (six-value enum, `/internal` + key) | Core `internalAuth.test.js`, `internalRoutes.test.js`; AI `test_core_client.py`, `test_internal_routes.py`; GW `internal.test.js` | integration | pass |
| Parser, live | live check 08 | manual | 2026-10-12, 15/15 |
| FE-4 parse-time skill embeddings | AI `test_embeddings.py::parse-time embeddings` | integration | pass |
| FE-5 / FR-B9 profile skill re-embedding | Core `skillEmbeddingSync.test.js`; AI `test_embeddings.py::user skill profiles`; GW `embeddingsRoute.test.js`; FE `components/embeddings/SkillEmbeddingsCard.spec.jsx` | integration | pass |
| CON-8 skill normalisation and aliases | AI `test_embeddings.py::normalisation`, `test_skill_aliases.py`, `test_role_skill_descriptions.py::aliases` | unit | pass |
| Curated descriptions, seed set read-only | AI `test_skill_descriptions.py`, `test_embeddings_descriptions.py` | unit | pass |
| Frozen embedding config: model, text modes, threshold 0.73 by pair kind with guards | AI `test_embeddings_descriptions.py::threshold`, `test_professions.py::search_related` | unit | pass |
| Real model sanity: related > 0.73 > unrelated | AI `test_embeddings.py` slow test | integration (real model) | pass |
| Known false positives Redux ↔ Redis 0.744, React ↔ Python 0.776 | AI `test_embeddings.py` slow tests | integration (real model) | **xfail (strict)** — see TEST_LOG "Known expected failures" |
| Embeddings, live | live checks 09a (15/16, the 1 failure was in the check script) and 09a2 (13/13) | manual | 2026-10-13 / 2026-10-14 |

## Module 3 — profile (FR5.x) and Module 4 — CV generator (FR6.x)

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FR5.1–FR5.13 profile field rules, partial saves, exact error paths | Core `profileValidation.test.js`; FE `validation/validateProfile.test.js`, `pages/ProfileBuilderPage.spec.jsx` | unit + integration | pass |
| Shared limits identical in Core, AI and frontend | Core `profileLimits.parity.test.js`; AI `test_profile_limits.py` | unit | pass |
| AI verify payload validation (422 shape, values not echoed) | AI `test_verify_validation.py` | integration | pass |
| FR6.1–FR6.5 CV generator settings and data | Core `generatedCvValidation.test.js` | integration | pass |
| FR6.8 / USE-3 minimum content (`PROFILE_INCOMPLETE`) | Core `generatedCvValidation.test.js`; FE `pages/CVGeneratorPage.spec.jsx` | integration | pass |
| Validation, live | live check 06 | manual | 2026-10-12, 13/13 |

## Module 5 — professions and matching groundwork

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FE-2 profession database (O*NET + ESCO selection, cleaning, overrides survive re-imports) | AI `test_professions.py` | unit + integration | pass |
| FE-3 groundwork: FAISS role-skill index, `search_related`, `mutual_nn` | AI `test_professions.py::index`, `::search_related`, `test_role_skill_descriptions.py::test_index_renormalises_stale_stored_keys` | unit | pass |
| Credit rule (same key 1.0; described ≥ 0.73 + mutual 0.5; mixed ≥ 0.73 0.5) | documented in the frozen configuration; pair kinds tested in `test_professions.py::search_related` | unit | pass (rule itself not yet used by matching) |
| Background credit rate (unrelated profile credited ≤ 5 % and ≤ 0.5 × related) | AI `test_background_credit_rate.py` (slow); `AIServices/eval/background_credit_rate.py` | evaluation (real data) | 2026-10-15: chef 3.0 % vs web 12.2 % — pass |
| Role-skill description coverage | `AIServices/eval/role_skill_coverage.py` | evaluation (real data) | 2026-10-15: distinct 20.2 %, occurrences 38.2 % |
| Module 5 career matching: 8 sanity profiles (expectations committed first), top-3 / top-5 hit rate, chef control | `AIServices/eval/career_matching/run_eval.py`, `profiles.json`, `results/report.md` | evaluation (real data) | 2026-10-16: top-3 6/7 (pass), top-5 6/7 (fail), chef 15.0 % (pass) — pass mark not fully met; **accepted by team decision** (all three alternatives the same or worse); superseded by Module 5.1 below (2026-10-17: 7/7, 7/7, 15.0 %) |
| Module 5 ESCO-bias options (a) knowledge skills only, (b) phrases → tools, (c) full mixed credit ≥ 0.80 / 0.85 — measured, none adopted | `AIServices/eval/career_matching/options.py`, `results/options.json` | evaluation (real data) | 2026-10-16: none reaches top-5 7/7; (c) 0.80 lifts the chef to 20.0 % |
| FR7.2 only IT / related roles: ISCO 3521 excluded (ESCO re-import through the 9c pipeline) | 9c CLI dry run + publish on real data | manual | 2026-10-16: exactly 13 removed, 130 active, background check passed |
| FR7.1 the user's latest skills: merged profile skills, only when embeddings are done; re-normalised through today's aliases | AI `test_matching.py::test_user_skills_are_normalised_through_todays_aliases`, `::test_pending_embeddings_and_missing_profiles` | integration | pass |
| FE-3 / FE-4 skill-to-skill credit rule (matched 1.0; described + mutual 0.5; mixed 0.5; kind from description status) | AI `test_matching.py::test_credit_rule_…`, `::test_the_best_pair_…`, `::test_credits_agree_with_a_brute_force_reading_of_the_rule` | unit + integration | pass |
| FR7.2 / FR7.3 every active profession scored (search_related with k = all), ranked highest first | AI `test_matching.py::test_scores_every_profession_with_the_credit_rule`, `::test_search_related_is_asked_for_every_role_skill`, `::test_ranking_…` | integration | pass |
| Match % = credits over required skills (O\*NET in-demand, ESCO essential, topped up to 10) | AI `test_matching.py::test_onet_required_…`, `::test_short_lists_…`, `::test_esco_required_…`, `::test_match_percent_…` | unit | pass |
| Duplicate roles across sources merged on exact titles only | AI `test_matching.py::test_exact_titles_merge_…` | unit | pass |
| FR7.4 / FR7.5 / FR7.7 breakdown (held / related / missing), template explanation, stored gap list; low-match flag | AI `test_matching.py::test_explanation_…`, `::test_low_match_note_and_details`, `::test_scores_every_profession_…` | unit + integration | pass |
| Result cache per user, invalidated by skill, profession, index or taxonomy-file changes | AI `test_matching.py::test_the_cache_is_used_and_invalidated` | integration | pass |
| **security** — a user only ever gets their own matches (user id from the JWT only; other ids in query / body / headers ignored; `X-User-Id` only with the internal key) | Core `careerMatches.test.js::identity`; AI `test_matching.py::test_list_and_detail_routes` | integration | pass |
| FR7.10 distinct, safe errors: EMBEDDINGS_PENDING / MODEL_LOADING / INDEX_BUILDING / NO_PROFESSIONS (503 + Retry-After), MATCHING_UNAVAILABLE (503), MATCHING_TIMEOUT (504), PROFESSION_NOT_FOUND (404) | AI `test_matching.py::test_not_ready_states_…`, `::test_unknown_inactive_and_malformed_ids`; Core `careerMatches.test.js` (errors, validation) | integration | pass |
| Logging without personal data (user id hashed; no skills) | AI `test_matching.py::test_list_and_detail_routes`; Core `careerMatches.test.js::logging`; manual log scan | integration + manual | pass; 2026-10-16: 0 raw ids after the fix |
| Gateway route `/api/career-matches` → Core; `/internal/matching/*` blocked | GW `careerMatchesRoute.test.js` | integration | pass |
| Career matching API, live (gateway → Core → AI, real profile) | Module 5 Part 2 manual check (TEST_LOG) | manual | 2026-10-16: list, cached list, details, 404, 401 as expected |
| FR7.3 at least 3 matches shown, highest first (top-up when filters leave fewer) | FE `pages/careers/careerRules.test.js`; FE `pages/CareerMatchesPage.spec.jsx` (list, filters) | unit + component | pass |
| FR7.4 required skills held / related / missing (icon **and words**; related names the user skill behind it); optional skills | FE `CareerMatchesPage.spec.jsx` (details); `careerRules.test.js` (skill notes) | component | pass |
| FR7.5 / FR7.6 explanation and details for a career; merged roles show both source lists; ESCO tooltip; attribution | FE `CareerMatchesPage.spec.jsx` (details) | component | pass |
| FR7.7 "Generate learning path (coming soon)" disabled, with the gap count | FE `CareerMatchesPage.spec.jsx` (merged details) | component | pass |
| FR7.8 sort and filter (category, source, minimum %), instant | FE `CareerMatchesPage.spec.jsx` (sorting and filtering); `careerRules.test.js` | unit + component | pass |
| FR7.9 back to the dashboard, always visible | FE `CareerMatchesPage.spec.jsx` (states) | component | pass |
| FR7.10 page states: loading, no skills, each 503 code, 504, generic error, low match, pending polling every 5 s only while visible | FE `CareerMatchesPage.spec.jsx` (states); `careerRules.test.js` (error views) | component | pass |
| Accessibility: keyboard list navigation, labelled controls, no nested buttons, status not by colour alone | FE `CareerMatchesPage.spec.jsx` (keyboard, ESCO row, skill rows) | component | pass |
| Career Matching page, browser walkthrough | Module 5 Part 3 checklist (TEST_LOG) | manual | 2026-10-16: steps 1–12 passed; optional step 13 not run |
| Deactivation reason: "not in dataset" vs "excluded by role filter" | AI `test_professions.py::test_publish_deactivates_…`, `::test_a_profession_no_longer_in_the_dataset_…`, `::test_isco_filter_reason_corrects_…` | integration | pass |

### Module 5.1 — role-aware ESCO phrase mapping (adopted 2026-10-17)

| Requirement | Tests | Type | Status |
|---|---|---|---|
| Map validator (build check): skills in the skill list, ≤ 8 per pair, no duplicates, occupation / skill URIs and relation in the active ESCO data | AI `test_esco_role_map.py::test_the_validator_reports_every_rule`, `::test_the_real_map_is_valid_build_check` (runs `scripts/check_esco_role_map.py`), `::test_an_invalid_map_fails_the_import` | unit + data check | pass (real map: 2,160 entries, 846 mapped, valid) |
| Import transform: a mapped phrase becomes ONE requirement group (label, alternatives, phrase, URI, type, source role_map); unmapped phrases unchanged; no split | AI `test_esco_role_map.py::test_a_mapped_phrase_becomes_one_group_and_unmapped_phrases_stay` | unit | pass |
| Any-of credit (1.0 via any alternative); phrase itself still matched; related fallback 0.5 unchanged; required count unchanged; explanation names the skill and the phrase | AI `test_esco_role_map.py::test_any_one_alternative_satisfies_the_group` | unit | pass |
| Top-up to 10 counts a group as one requirement | AI `test_esco_role_map.py::test_the_top_up_counts_a_group_as_one_requirement` | unit | pass |
| URI drift after a re-import: preview shows adjusted live → staged, drop flag, essential pairs not in the map, stale entries; validator reports the drifted URI | AI `test_esco_role_map.py::test_uri_drift_after_a_reimport` | integration | pass |
| Publishing applies the map and never edits it; post-check figure | AI `test_esco_role_map.py::test_publishing_applies_the_map_and_never_edits_it` | integration | pass |
| Post-check fails (rolled back) when the adjusted count drops unexpectedly | AI `test_esco_role_map.py::test_an_unexpected_drop_fails_the_post_check_and_rolls_back` | integration | pass |
| Snapshot / restore include the map (restored and reloaded; post-restore count checked) | AI `test_esco_role_map.py::test_snapshot_and_restore_include_the_map` | integration | pass |
| Career-match cache key includes the map hash (old results refresh) | AI `test_esco_role_map.py::test_the_career_match_cache_key_follows_the_map` | unit | pass |
| UI: named-skill label; "Held via Kotlin (shows: …)"; missing group lists alternatives | FE `careerRules.test.js` (groups); `CareerMatchesPage.spec.jsx` (ESCO requirement groups) | unit + component | pass |
| Admin: adjusted requirements with the original phrase; preview role-map counts and drop flag | FE `ProfessionsTab.spec.jsx` (Module 5.1); `PreviewPublishTab.spec.jsx` (ESCO role map) | component | pass |
| ESCO re-import through the normal pipeline (snapshot first, same 130 roles) | Module 5.1 manual step (TEST_LOG) | manual (real data) | 2026-10-17: published, 846 adjusted, post-check 846 = 846, background PASS |
| Official evaluation: old 8 (official) and new 6 (not blind), plus background check | `eval/career_matching/run_eval.py` (`--profiles`), `results/module5.1_{old8,new6}/` | evaluation (real data) | 2026-10-17: old top-3 7/7, top-5 7/7, chef 15.0 %; new top-5 6/6; background 3.2 % vs 12.9 % PASS; all 14 profiles identical to the sandbox |
| Mapping precision (user spot check of 40 random mapped entries) | `eval/esco_phrase_mapping/spot_check.csv` | manual | 40 / 40 (Wilson 95 % lower bound ≈ 91 %) |

## Module 6 — learning paths (FR7.7, FR8.1–FR8.9; done 2026-10-18)

| Requirement | Tests | Type | Status |
|---|---|---|---|
| Structure: missing required rows, chosen any-of alternative, cap 8 essential first, quick wins, nearest-neighbour order | AI `test_learning_structure.py::test_tiers_then_quick_wins_then_nearest_neighbours`, `::test_without_vectors_the_role_order_is_kept`, `::test_any_of_choice_and_invalid_choices`, `::test_build_from_a_career_match`, `::test_cap_of_eight_modules_essential_first` | unit + integration | pass |
| Prerequisites validated (pair, in path, not self, duplicate, cycle) and applied by a minimal reorder | AI `test_learning_structure.py::test_prerequisite_validation_rules`, `::test_prerequisites_move_only_what_must_move` | unit | pass |
| Internal structure / state routes (X-Internal-Key, X-User-Id, errors); not reachable through the gateway | AI `test_learning_structure.py::test_route`; Gateway `aiRoute.test.js` (`/internal/learning/*` blocked, `/api/learning-paths` proxied) | integration | pass |
| Paths and their snapshot use profile skills only (CV, profile, GitHub); learning skills count in the match % and are reported as unverified | AI `test_learning_structure.py::test_paths_use_profile_skills_and_state_reports_the_hashes`, `::test_learning_skills_count_and_are_reported_as_unverified` | integration | pass |
| Enrichment: links built by our code, only role / module / skill names / cost preference sent, English only, cache follows the cost preference | AI `test_learning_enrich.py::test_enrichment_with_links_built_by_our_code`, `::test_only_role_modules_skill_names_and_preferences_are_sent`, `::test_the_cache_key_includes_the_preferences` | unit | pass |
| **security** — 0 URLs from the LLM; hours 2–80, total ≤ 400; platforms only YouTube / Coursera / Udemy / edX / Official docs (freeCodeCamp rejected); module set = path set | AI `test_learning_enrich.py::test_invalid_outputs_never_reach_a_path` (13 cases), `::test_total_hours_over_400_and_a_rejection_replaced_by_the_retry` | unit | pass |
| Rejection-reason logging: failed check names only (never content) in the log and `llm_usage.reject_reason` | AI `test_learning_enrich.py::test_invalid_outputs_never_reach_a_path`, `::test_total_hours_over_400_and_a_rejection_replaced_by_the_retry` | integration | pass |
| Free-only drops paid; paid labelled "AI recommendation, check before buying"; "Suggest another resource" excludes shown titles | AI `test_learning_enrich.py::test_free_only_drops_paid_and_paid_is_labelled`, `::test_suggest_another_resource`, `::test_routes` | unit + integration | pass |
| Core: consent (bumped notice), create, saved without enrichment on LLM failure, one per career / max 5, validation, AI errors hidden | Core `learningPaths.test.js` (consent; create) | integration | pass |
| Core: ownership, module status, completion → learning skill → AI refresh, undo, never wiped by a profile save | Core `learningPaths.test.js` (reading, ownership and progress) | integration | pass |
| Core: freshness, regenerate keeping progress and feedback, completed learning skill starts completed, feedback, suggest more (consent, failure, cap 10) | Core `learningPaths.test.js` (Part 6) | integration | pass |
| UI: list, path page (order, status, timeline, labels, search links, no-enrichment note), completion, setup dialog with consent retry, errors | FE `LearningPaths.spec.jsx`; `pathRules.test.js` | component + unit | pass |
| UI: 👍 / 👎, "Suggest another resource" with consent, Regenerate banner | FE `LearningPaths.spec.jsx` (Part 6); `pathRules.test.js` (banner text) | component + unit | pass |
| Career Matches: Generate button enabled, "includes N unverified skills"; learning wording | FE `CareerMatchesPage.spec.jsx` (Module 6); `careerRules.test.js` (Module 6) | component + unit | pass |
| Structure evaluation rules 1–5 | `AIServices/eval/learning_paths/run_structure_eval.py` | evaluation (real data) | 2026-10-18: 24 / 24 |
| Manual review of real-Gemini paths (rule 9) | `AIServices/eval/learning_paths/manual_review.csv`, `summarise_manual_review.py` | manual | 2026-10-18: 23 recommendations, 5 paths — exists 82.6 %, relevant 87.0 % (without freeCodeCamp 90.5 % / 95.2 %); hours plausible not recorded |

## Module 7 — skill verification quizzes, AIServices (Parts 2–3; Core / UI not built yet)

| Requirement | Tests | Type | Status |
|---|---|---|---|
| Key profiles: quiz features on the assessment key, every other feature on the default key; usage records name the profile; status shows variable names, never keys | AI `test_quiz.py::test_feature_to_profile_mapping`, `::test_assessment_features_use_the_assessment_provider_and_record_the_profile`, `::test_the_service_client_builds_one_provider_per_key` | unit + integration | pass |
| Missing assessment key → `ASSESSMENT_KEY_MISSING` (503), no fallback to the default key, variable name logged only; LLM off → disabled for every profile | AI `test_quiz.py::test_missing_assessment_key_is_an_error_without_fallback`, `::test_llm_off_is_still_disabled_for_every_profile`, `::test_route_auth_validation_and_shape` | integration | pass |
| Global limits: the same RPM / TPM / RPD settings for every profile, separate counters; per-user quota shared | AI `test_quiz.py::test_global_limits_are_counted_per_profile_with_the_same_values`; `test_quiz_grading.py::test_every_profile_reads_the_same_limit_settings_with_separate_counters` | integration | pass |
| Blueprint: 20 = 16 MCQ + 4 short, 6 / 8 / 6 difficulty (40 points), ≥ 2 per sub-topic, 2 balanced batches; practice 5 MCQ on weak sub-topics | AI `test_quiz.py::test_full_blueprint_maths` (6 cases), `::test_blueprint_limits_and_practice` | unit | pass |
| Sub-topics: hint normalised and used; else LLM (4–8, ≤ 60 chars, unique, no URLs) cached per normalised skill | AI `test_quiz.py::test_hint_subtopics_…`, `::test_llm_topics_are_cached_…`, `::test_invalid_topics_get_the_corrective_retry` | integration | pass |
| Question validation: one correct option, 4 distinct options, sub-topic in list, slot set, no URLs, length limits, no duplicate stems; retry once then `QUIZ_GENERATION_FAILED` | AI `test_quiz.py::test_question_validation_named_checks` (14 cases), `::test_valid_batch_and_tech_names_pass`, `::test_invalid_questions_retry_once_then_quiz_generation_failed` | unit + integration | pass |
| **data integrity** — near-duplicates (cosine ≥ 0.90) rejected against the bank and within a batch; lost slots regenerated once; exact repeat skipped by the unique stem-hash index; old documents backfilled | AI `test_quiz.py::test_near_duplicates_…`, `::test_assembly_regenerates_slots_lost_to_duplicates_once_then_fails`; `test_quiz_grading.py::test_an_exact_duplicate_stem_…`, `::test_old_questions_without_a_stem_hash_are_backfilled` | integration | pass |
| Assembly: unseen bank questions first, only missing slots generated, seen ids recorded, bank reuse with zero LLM calls, practice mode | AI `test_quiz.py::test_full_quiz_generates_once_then_reuses_the_bank_without_llm_calls`, `::test_only_missing_slots_are_generated`, `::test_practice_mode_uses_only_the_weak_subtopics`, `::test_embedding_model_not_ready_stops_before_llm_calls` | integration | pass |
| **privacy** — only skill names, sub-topics, slots and bank stems sent for generation; answers minimised and delimited for grading; grade cache stores a hash, never the answer | AI `test_quiz.py::test_nothing_about_the_user_is_sent`; `test_quiz_grading.py::test_injection_text_stays_data_and_is_graded_normally`, `::test_cached_results_need_no_llm_call` | integration | pass |
| **privacy** — `quiz_seen` deleted with the account; the shared bank stays | AI `test_quiz_grading.py::test_quiz_seen_is_deleted_with_the_account` | integration | pass |
| Short-answer grading: one call for ≤ 4 items, score = covered / total by code, empty answer 0 without the LLM, temperature 0 | AI `test_quiz_grading.py::test_one_call_for_all_items_…`, `::test_empty_answers_score_zero_without_the_llm` | integration | pass |
| **security** — instructions inside an answer stay data (fake delimiter defused, contact details removed) | AI `test_quiz_grading.py::test_injection_text_stays_data_and_is_graded_normally` | integration | pass |
| Grading validation: ids match, indices valid and unique, no URLs, feedback ≤ 200; retry once then `QUIZ_GRADING_FAILED`; unknown / non-short id → 422 | AI `test_quiz_grading.py::test_invalid_indices_…`, `::test_grade_schema_named_checks` (3), `::test_unknown_or_non_short_ids_are_422_errors` | unit + integration | pass |
| Grade cache (no LLM on a repeat); `automatic_retry` not counted against the user quota | AI `test_quiz_grading.py::test_cached_results_need_no_llm_call`, `::test_automatic_retry_is_not_counted_against_the_user_quota` | integration | pass |
| Internal routes `/internal/quiz/assemble`, `/internal/quiz/grade`: X-Internal-Key (401 / 403), X-User-Id (400), validation (422) | AI `test_quiz.py::test_route_auth_validation_and_shape`; `test_quiz_grading.py::test_grade_route_auth_and_validation` | integration | pass |
| **privacy** — rejected LLM answers logged by check name and slot / item position only, never prompt or answer text | AI `test_quiz.py::test_rejection_logs_name_the_check_and_slot_only`, `::test_reject_locations_fall_back_to_the_item_position`; `test_learning_enrich.py` (rejection logging) | integration + unit | pass |
| quiz_generate accepts a bare JSON list (wrapped as `{"questions": [...]}`); other features still reject it; prompt v2 asks for one object | AI `test_quiz.py::test_a_bare_list_is_accepted_for_quiz_generate`, `::test_a_bare_list_is_still_rejected_for_other_features` | integration + unit | pass |
| **privacy** — other schema errors logged as `schema:<type>@<field path>` only; never the error's input or message | AI `test_quiz.py::test_schema_errors_log_type_and_path_only_never_content` | integration | pass |
| **privacy** — ONE AI consent for all features (2026-12-03): the notice lists CV / profile text, skills and learning preferences, quiz answers and mock interview answers, and the protections; an older consent counts as none for CV assist, learning paths and quizzes; one agreement unlocks all; withdrawal locks all | Core `aiConsent.test.js`, `aiAssist.test.js::the consent state carries…`; FE `AiConsentDialog.spec.jsx`, `AiConsentCard.spec.jsx`, `LearningPaths.spec.jsx` (consent) | integration + component | pass |
| Core skill verification: auth + consent on every endpoint; skills list from all sources with attempts left, in-progress and verified state | Core `skillVerification.test.js::consent and auth`, `::GET /skills` | integration | pass |
| **security** — no answers, key points or explanations before grading (also while grading); owner only | Core `skillVerification.test.js::a full quiz: 20 questions WITHOUT answers…`, `::owner only; no answers before grading, also while grading` | integration | pass |
| Quiz creation: skill in profile, learning-path hints, option shuffle map, one in-progress per skill (unique partial index), practice from weak sub-topics | Core `skillVerification.test.js::POST /quizzes` | integration | pass |
| Daily limits per Asia/Karachi day: full 3 / practice 5, separate; failed build not counted; expired counted | Core `skillVerification.test.js::daily limits…`, `::the Asia/Karachi day starts at 19:00 UTC` | integration + unit | pass |
| Time: 30 minutes, 30 s submit grace, lazy expiry on read, autosave only while open, one submit | Core `skillVerification.test.js::reading, autosave and time` | integration | pass |
| Scoring: weights 1/2/3, MCQ all-or-nothing, short = AI score × weight, per sub-topic, weak < 60 %, levels 85 / 70 / 50 | Core `skillVerification.test.js::scoring` | integration + unit | pass |
| Verified skills: full quiz ≥ 70 % only, best score kept, practice never changes level / verified skills | Core `skillVerification.test.js::the best verified score is kept…`, `::practice never changes…` | integration | pass |
| Grading failure → "grading" + background retry (automatic_retry, 3 tries), then a clear message | Core `skillVerification.test.js::grading retry` | integration | pass |
| **data integrity** — grading resumes after a restart (startup sweep, GET) with the same retry rules; an atomic lease means concurrent resumes grade once; the final "graded" write is conditional | Core `skillVerification.test.js::grading recovery` (4) | integration | pass |
| **privacy** — admin account deletion removes the user's quiz attempts and learning paths (other users' kept) | Core `skillVerification.test.js::account deletion` | integration | pass |
| Role assembly (AI): 3 MCQ per skill (easy / medium / hard), ≤ 10 skills, ≤ 2 batched calls, unseen first, full reuse 0 calls, cached topics or "general", validation retry, dedup-lost slot refilled, route auth | AI `test_quiz_role.py` (7) | integration | pass |
| Role assessment (Core): role must be a career match; skill selection (required → optional, cap 10, any-of held option else first); 40 min; 2 per role and day; one in progress per role | Core `roleAssessment.test.js::selection`, `::POST /quizzes (mode role)` | integration + unit | pass |
| Role scoring: instant, readiness %, per skill strong / partial / gap and held / missing; never changes verified skills or levels; GET /roles latest readiness | Core `roleAssessment.test.js::scoring` | integration | pass |
| Quiz generation on narrow skills: no LLM cache for generation (grading keeps it; a cache hit takes no quota); avoid list per needed sub-topic; fallbacks a (2 extra rounds, timeouts count as empty) → b (other sub-topic, same type / difficulty, least filled) → c (seen longest ago, ≤ 4, reused_seen); role a + c; counts-only logs | AI `test_quiz_fallbacks.py` (9) | integration | pass |
| Live: Android Studio full quiz for the reported user, on a copy of the bank and seen list | `scratchpad` live script (not a repo test) | manual (real API) | 2026-12-03: pass — 20 questions, 3 near-duplicates refilled by rounds 2–3, no fallback b / c, unfilled 0 |
| Role coverage: 0 questions → not_assessed (outside readiness), 1–2 → partialCoverage; < 15 questions (or < 3 per skill for small roles) → clear error, not counted; answers per request 20 (skill quiz) / 30 (role) | Core `roleAssessment.test.js::unfilled slots`, `::answers per request` | integration | pass |
| Live role assembly (opt-in): 4 skills, ≤ 2 calls, 1 / 1 / 1 per skill, second user 0 calls | AI `test_quiz_live.py::test_live_role_assembly_four_skills_then_a_second_user` (`-m llm_live`) | integration (real API) | 2026-12-03: pass — 1 call, 12 questions, unfilled 0, no rejections, second user 0 calls |
| Role generation speed: calls of 5, ≤ 3 in flight within the shared limiter; timeouts / rate limits as empty rounds; no warm-up endpoint (404) | AI `test_quiz_role.py` | integration | pass |
| Selected careers: select (no AI call, no limit) / remove / backfill from learning paths; role assessment only for selected careers (403 ROLE_NOT_SELECTED, not counted); /roles filtered | Core `roleAssessment.test.js::selected careers` | integration | pass |
| UI: select a career; Roles empty state + link; "Take role assessment" link; "Preparing… up to a minute"; role result actions (learn / "Practice this skill" with a graded full quiz with weak sub-topics, else "Take skill quiz" / verify / badge) | FE `RoleAssessment.spec.jsx`, `CareerMatchesPage.spec.jsx::selected careers` | component | pass |
| Live role build (10 skills, empty bank) and warm-up | scratchpad live script (not a repo test) | manual (real API) | 2026-12-03: cold build 34.0 s, 6 calls, 30 / 30; warm-up 25 / 30 (4 calls rate limited), next build 0.3 s, 2 unfilled |
| UI: Role Assessment — roles list (match %, readiness, attempts left, Start / Resume / Retake, limit reason, note, search), start with "Preparing…" and clear errors; role quiz (skill per question, 40 min); role results (readiness, per-skill held / missing and labels, not assessed, partial coverage, review) and actions (learning path open / create, verify skill) | FE `RoleAssessment.spec.jsx` | component | pass |
| UI: verified badges (display only) on career match details and the profile skills list; learning-path "Verify this skill" link; ?skill and ?tab=roles&role highlights | FE `RoleAssessment.spec.jsx::verified badges and links` | component | pass |
| UI: navigation — one config (groups, admin-only group, active rule); desktop sidebar collapsible to icons with tooltips, kept in localStorage (failures ignored); mobile drawer (Esc, backdrop, route change, focus trap, aria); user menu | FE `components/Navbar.spec.jsx` (10) | component | pass |
| UI: Skill Verification page — consent gate (AiConsentCard), tabs (My Skills, Role Assessment placeholder), keyboard tabs; shared Badge | FE `SkillVerification.spec.jsx::Badge`, `::Skill Verification page` | component | pass |
| UI: My Skills — source chips, level badge + score, attempts left, Verify / Resume / Try again, disabled with reason, empty / error, search > 15; start with "Preparing…", one request, clear errors | FE `SkillVerification.spec.jsx::My Skills`; `quizRules.test.js` | component + unit | pass |
| UI: quiz — server-clock timer (skew), resume, autosave (debounce + navigation), focus on question change, beforeunload, confirm with unanswered list, auto-submit at 0 | FE `SkillVerification.spec.jsx::quiz`; `quizRules.test.js` | component + unit | pass |
| UI: grading polling (5 s, stops with "Check again"); results (percent, level, verified, sub-topics, weak areas, review, key points, feedback); practice button and note | FE `SkillVerification.spec.jsx::grading and results` | component | pass |
| **security** — role quiz: no answers before grading, owner only, consent, matching errors without internals | Core `roleAssessment.test.js::POST /quizzes (mode role)`, `::access` | integration | pass |
| AI errors mapped to clear messages, no internals (key missing, generation failed, busy + Retry-After, daily AI limit, unreachable) | Core `skillVerification.test.js::AI errors become clear messages without internals` | integration | pass |
| Gateway: `/api/skill-verification/*` → Core; `/internal/quiz/*` blocked; 120 s timeout for quiz build / submit only | GW `aiRoute.test.js` (Module 7) | integration + unit | pass |
| Live: full "Python" quiz + one graded answer with the real assessment key (opt-in) | AI `test_quiz_live.py` (`-m llm_live`) | integration (real API) | 2026-12-03: first two runs **fail** (403 `PERMISSION_DENIED`, billing); later runs **pass** — latest: 20 questions, user B 0 LLM calls / 20 reused, sample answer 1.0; one batch retried after `schema:model_type`; see TEST_LOG |

## Module 8 — AI mock interview (FR10.1–FR10.11; InterviewService)

Paths: Interview = `InterviewService/tests/`.

| Requirement | Tests | Type | Status |
|---|---|---|---|
| Service skeleton: health, request ids, JWT + live user state from Core (fails closed), short cache; copied LLM client with its own key (`INTERVIEW_KEY_MISSING`, no fallback to another key); copied files carry the sync header | Interview `test_skeleton.py` (13) | unit + integration | pass |
| **privacy** — AI consent required (403 without it); `aiConsent` in Core's auth-state only for the current notice version | Interview `test_skeleton.py::test_missing_ai_consent_is_403`, `test_interview.py::test_consent_is_required`; Core `internalRoutes.test.js` (Module 8 aiConsent) | integration | pass |
| FE-1 / FR10.1 — the interview is for one of the user's selected careers still in their matches; others refused before any AI call | Interview `test_interview.py::test_roles_lists_the_selected_careers_from_core`, `::test_a_career_that_is_not_selected_is_refused_before_any_ai_call`, `::test_questions_are_for_the_role_and_avoid_is_per_role`; Core `interviewRoles.test.js` (5) | integration | pass |
| FE-3 / FR10.2 — plan of 7 slots (question 1 written), adaptive next questions validated, avoid list of earlier questions, invalid plan retried then 503 not counted, no greeting in question 1 | Interview `test_interview.py::test_the_plan_has_seven_slots_…`, `::test_an_invalid_plan_gets_one_retry_…`, `::test_the_avoid_list_holds_…`, `::test_the_next_question_comes_from_the_final_evaluation_…`, `::test_a_greeting_in_question_1_is_retried`, `::test_prepare_returns_the_turn_…` | integration | pass |
| FE-4 / FR10.3 — timers on the server (timezone-aware datetimes, remaining seconds, grace), time-up lines never repeated | Interview `test_interview.py::test_api_datetimes_are_timezone_aware_…`, `::test_timing_and_grace`, `::test_the_answer_timer_running_out_moves_on_…`; FE `pages/interview/InterviewRoomTimezone.spec.jsx` | integration + component | pass |
| Conversational interviewer: answer types (good / partial / off_topic / dont_know / clarify_request / candidate_question / non_answer), grounded follow-ups, curiosity follow-up, hidden cap, topic time budget, rephrase ×2 + offer, scaffold with 50 cap, non-answer once, no-letters input without AI | Interview `test_interview.py` (conversation tests: `::test_full_text_flow_…` to `::test_skipped_or_empty_main_answers_score_zero_without_the_llm`, `::test_topic_time_budget_…`) | unit + integration | pass |
| Candidate questions: brief reply + the question again (2 per question), 3rd → "Let's stay with the question:" without an AI reply, 4th in a row or a non-answer → move on; mixed answers scored; replies never leak expected points | Interview `test_interview.py::test_a_candidate_question_gets_a_brief_reply_…`, `::test_the_third_candidate_question_…`, `::test_a_fourth_candidate_question_in_a_row_…`, `::test_a_non_answer_after_stay_…`, `::test_no_letters_after_stay_…`, `::test_a_real_answer_after_stay_…`, `::test_a_mixed_answer_…`, `::test_a_candidate_question_when_time_runs_out_…` | integration | pass |
| Interviewer-line guarantees: schema checks (no URLs, lengths, quotes verified, repeated follow-ups / scaffolds / transitions, reply length, greeting, report strengths) with one corrective retry | Interview `test_interview.py::test_evaluation_schema_rules`, `::test_interviewer_line_guarantees`, `::test_based_on_quotes_…`, `::test_a_repeated_follow_up_…`, `::test_scaffold_reuse_check_…`, `::test_reply_and_report_and_greeting_checks`, `::test_neutral_transitions_never_repeat` | unit | pass |
| FE-5 / FR10.5, FR10.6 — technical accuracy: sanity cap, short-answer cap, prompting penalty (−5 per needed probe, max −15) | Interview `test_interview.py::test_scoring_formulas`, `::test_prompting_penalty_formula`, `::test_probing_follow_ups_that_were_needed_cost_5_each_…` | unit + integration | pass |
| FE-6 / FR10.7 — behavioural analysis: wpm and fillers, Delivery (pauses / silence / pace / fillers), Presence (on-device numbers, ≥ 10 frames), Language cap; metrics validated and stored only for spoken answers in video mode | Interview `test_interview.py::test_speech_flow_…`, `::test_speech_answers_get_delivery_metrics_…`, `::test_delivery_formula`, `::test_presence_and_the_confidence_formula`, `::test_language_is_capped_…`, `::test_visual_and_speech_metrics_are_validated_…`; FE `pages/interview/pauses.test.js`, `visual/metrics.test.js` | unit + integration | pass |
| FE-7 — score breakdown: Communication, Confidence 40/40/20 from answered questions only (null under 2), overall average of available categories | Interview `test_interview.py::test_overall_text_and_speech`, `::test_skipped_questions_are_excluded_from_confidence_…`, `::test_the_overall_total_averages_…`, `::test_the_report_gets_the_confidence_breakdown_…`, `::test_with_fewer_than_2_answered_questions_…`, `::test_a_video_interview_without_any_spoken_answer_…` | unit + integration | pass |
| FE-8 / FR10.8 — feedback report (summary, strengths, improvements; covered / missed points); failed report retried by completing again | Interview `test_interview.py::test_prompt_rules_notes_only_stricter_coverage_and_debrief`, `::test_a_failed_report_is_retried_by_completing_again`; FE `pages/interview/Interview.spec.jsx` (report) | integration + component | pass |
| FE-9 / FR10.9 — text mode; FE-2 / FR10.4 — video mode with spoken interviewer, speech-to-text, self-view, calibration; nothing recorded or uploaded (only numbers sent) | FE `pages/interview/Interview.spec.jsx`, `InterviewVoice.spec.jsx`, `interviewRules.test.js` | unit (component + node) | pass |
| FR10.10 / FR10.11 — navigation back, error messages; busy handling: answer saved first, turn budget, `INTERVIEWER_BUSY` with retry delay, fallback model once, unexpected AI errors never a 500, unreadable provider body retryable; room countdown, 3 automatic retries, Keep waiting / Try again / Save & exit, 60 s client timeout | Interview `test_interview.py::test_an_overloaded_llm_is_interviewer_busy_…`, `::test_the_turn_budget_returns_busy_quickly`, `::test_rate_limits_and_timeouts_are_busy_…`, `::test_an_unexpected_ai_side_error_is_never_a_500`, `::test_a_200_with_an_unreadable_body_…`, `::test_the_fallback_model_is_tried_once_…`, `::test_evaluation_failure_retry_…`; FE `pages/interview/Interview.spec.jsx` (busy), `services/interviewService.timeout.spec.js` | integration + component | pass |
| Daily limits on by default (3 per Asia/Karachi day; per-user quota 276 = 3 × 92 worst-case calls); one interview in progress always; both flag states; failed creation not counted; lazy expiry | Interview `test_interview.py::test_limits_are_on_by_default_…`, `::test_with_limits_off_…`, `::test_with_limits_on_…`, `::test_failed_generation_is_not_counted`, `::test_lazy_expiry_…` | unit + integration | pass |
| **privacy** — session-only notes never public and never sent to another session; logs without answer text; ownership and delete; interviews deleted with the account (InterviewService down: still deleted, logged without details) | Interview `test_interview.py::test_notes_are_stored_…`, `::test_another_sessions_notes_…`, `::test_evaluation_failure_retry_and_logs_without_answer_text`, `::test_ownership_and_delete`, `::test_internal_routes_need_the_key_…`; Core `skillVerification.test.js` (account deletion) | integration | pass |
| FE-3 / FR-B11 (Module 10) — InterviewService errors in the admin error log: unhandled (type + frames, no exception text), `INTERVIEWER_BUSY` (cause + count), LLM failures (code, status, check names); masked; `/internal/logs`; merged by Core with partial notice; alerts from `interview` | Interview `test_error_logging.py` (6); Core `adminLogs.test.js`, `alerts.test.js` | unit + integration | pass |
| Gateway: `/api/interview/*` → InterviewService, 120 s for session POSTs, `/internal/*` blocked, 502 when down | GW `interviewRoute.test.js` (4) | integration | pass |
| Live: end-to-end conversational interview and answer-type accuracy with the real interview key (opt-in, test user, `interview_db_test`) | Interview `test_interview_live.py` (`-m llm_live`) | integration (real API) | 2026-12-04: **pass** in several runs (end-to-end 6–22 Gemini calls, 16–127 s; answer-type set 21/21 correct twice); other runs failed only on Gemini 503 / timeouts, not assertions — see TEST_LOG |

## Module 9 — Career Readiness Dashboard (FR11.1–FR11.9; Part 2: backend)

Paths: Core = `CoreServices/tests/`, Interview = `InterviewService/tests/`, GW = `API Gateway/tests/`.

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FR11.1 — readiness score per selected career: proof .40 + match .20 + interview .25 + learning .15, rounded; levels at 80 / 60 / 40; closest career; missing parts 0 `not_started` | Core `readiness.test.js` (`readiness formula and levels`, `components`); `readinessApi.test.js::three selected careers: …`, `::missing parts are 0 not_started; …` | unit + integration | pass |
| FR11.1 — proof source: latest role assessment over verified skills; share of required skills verified (any-of options count, optional skills do not) | Core `readiness.test.js::proof: the role assessment wins …`, `::proof: share of required skills verified …`; `readinessApi.test.js::?roleId= picks a selected career: …` | unit + integration | pass |
| FR11.2 — strengths (verified with level, held unverified, role-assessment strong) and gaps (missing required, role-assessment gap / partial), deduplicated | Core `readiness.test.js` (`strengths and gaps`); `readinessApi.test.js::three selected careers: …` | unit + integration | pass |
| FR11.3 — top 5 career matches with match % and a selected flag; match from the list, else from the detail | Core `readiness.test.js::match: from the list, else from the detail; …`; `readinessApi.test.js::three selected careers: …`, `::?roleId= …`, `::no selected careers …` | unit + integration | pass |
| FR11.4 — learning progress: path completed / total, pending modules (max 5); no path → `not_needed` at match ≥ 90 | Core `readiness.test.js::learning: …`; `readinessApi.test.js::three selected careers: …`, `::?roleId= …` | unit + integration | pass |
| FR11.5 — interview scores and trends: per role mean of the last 3 (that role only), latest categories, last 20 history oldest first | Interview `test_interview.py::test_summary_by_role_averages_the_last_3_of_that_role_only`, `::test_summary_history_is_the_last_20_oldest_first`; Core `readiness.test.js::interview: …`; `readinessApi.test.js::three selected careers: …` | unit + integration | pass |
| FR11.6 — recommendations: rule order (learn, continue path, verify, role assessment, interview / weakest category < 50), max 2 per skill rule, max 5; existing frontend routes; "select a career" when none selected | Core `readiness.test.js` (`recommendations`, 4); `readinessApi.test.js::three selected careers: …`, `::?roleId= …`, `::no selected careers …` | unit + integration | pass |
| FR11.7 — latest saved activity: computed on every request from current data (no cache in Core); widget refresh in the UI | Core `readinessApi.test.js` (latest of two role assessments used) | integration | backend pass; UI not built (Part 3) |
| FR11.8 — navigation | — | — | not built (Part 3, frontend) |
| FR11.9 — errors per widget: AIServices down → readiness `null`, matches section unavailable; InterviewService down → interview 0 `unavailable` with a note, readiness still computed; a career no longer matched → `null` with a note; one failure never fails the response | Core `readiness.test.js::match or proof unavailable → …`; `readinessApi.test.js::AIServices down …`, `::InterviewService down …`, `::a selected career that is no longer in the matches …` | unit + integration | pass |
| **privacy** — auth required; the user only from the JWT (X-User-Id / own summary path); another user's paths, assessments, verified skills and interviews never used | Core `readinessApi.test.js::auth is required`, `::three selected careers: …` (calls checked), `::missing parts are 0 not_started; another user's results are never used` | integration | pass |
| Performance — match details at most 3 at a time; 3 careers on stub services: 97 ms | Core `readiness.test.js::mapLimit …`; `readinessApi.test.js::three selected careers: …` | unit + integration | pass |
| Gateway: `/api/readiness` → Core with the token and query, long AI timeout for `GET` only, `/health` entry | GW `readinessRoute.test.js` (4) | integration | pass |

## Module 10 — admin

| Requirement | Tests | Type | Status |
|---|---|---|---|
| FE-3 / FR-B11 / REL-2 error logs, security events, alerts | Core `errorLogging.test.js`, `internalLogs.test.js`, `alerts.test.js`, `adminLogs.test.js`, `mask.test.js`; AI `test_error_logging.py`, `test_internal_logs.py`, `test_mask.py`; GW `errorReporting.test.js`; FE `pages/admin/AdminLogsPage.spec.jsx` | unit + integration | pass |
| Error logging, live | live check 05 | manual | 2026-10-12, 20/20 |
| FE-4 profession CRUD (pass-through, admin-only, AdminLog) | Core `adminProfessions.test.js`; AI `test_professions.py::routes` | integration | pass |
| FR12.4 import jobs, lock, heartbeat, recovery | AI `test_taxonomy_jobs.py` | unit + integration | pass |
| FR12.4 uploads: ZIP / CSV, required files named exactly, validation | AI `test_taxonomy_uploads.py` | unit + integration | pass |
| FR12.5 preview before publishing (diff, checks, staging indexes, UI = CLI) | AI `test_taxonomy_preview.py` | integration | pass |
| FR12.4 publish, snapshots, restore (202 + polling), rollback, crash recovery | AI `test_taxonomy_publish.py` | integration | pass |
| FR12.4 command-line importers: dry run writes nothing live and cancels its job, failed validation reported, `--i-understand-background-check` required to publish past a failed check, refused under the lock, "service running" warning, flags reach the run; audit record `created_by = "cli"` | AI `test_taxonomy_cli.py` | integration | pass |
| Crash recovery and clean-up run periodically and survive a failed round (`run_recovery`, `run_cleanup`) | AI `test_taxonomy_cli.py::test_recovery_loop_runs_periodically_and_survives_a_failure`, `::test_cleanup_loop_runs_periodically_and_survives_a_failure` | unit | pass |
| FR12.4 direct edits: overrides, skill taxonomy, seed read-only, vector repair | AI `test_taxonomy_edits.py` | integration | pass |
| Taxonomy through Core (admin identity from JWT, pass-through, AdminLog, abort) | Core `adminTaxonomy.test.js`; AI `test_taxonomy_uploads.py::test_upload_needs_a_valid_admin_header_before_reading_the_body`, `::test_client_disconnect_during_upload_leaves_no_job` | integration | pass |
| Taxonomy through the gateway (100 MB stream, 413, timeout, rate limit) | GW `taxonomyRoutes.test.js` | integration | pass |
| Taxonomy, real data | 9c Parts 2–7 manual checks (uploads, dry runs, publish/restore with 12 measures unchanged, edits restored identical, Core 403, gateway 413) | manual | 2026-10-15, all passed |
| Admin UI: five tabs, lock banner (who and what holds it), lock polled every 2 s only while held | FE `pages/admin/AdminTaxonomyPage.spec.jsx` | unit (component) | pass |
| Admin UI: Data sources — counts, versions, O*NET / ESCO file hints, attribution text, upload progress, 100 MB client check, 413 / 422 / 504 messages, upload disabled under the lock | FE `pages/admin/taxonomy/DataSourcesTab.spec.jsx` | unit (component) | pass |
| Admin UI: Preview & publish — loading / empty / error / running / failed / success; diff and checks; **publish button rules** (previewed only, not under the lock, amber background warning with chef and web rates needs “I understand”); 409 messages; polling every 2 s only while running, paused while the browser tab is hidden | FE `pages/admin/taxonomy/PreviewPublishTab.spec.jsx`; rules in `pages/admin/taxonomy/taxonomyRules.test.js` | unit (component + node) | pass |
| Admin UI: History — snapshots, restores, jobs; **restore dialog lists exactly what is undone** and needs RESTORE typed; 429 shown in the dialog; running restore polled until it finishes | FE `pages/admin/taxonomy/HistoryTab.spec.jsx` | unit (component) | pass |
| Admin UI: Professions — override markers, save sends only changed fields, reset to dataset value, no reset for manual professions, 409 busy, everything disabled under the lock | FE `pages/admin/taxonomy/ProfessionsTab.spec.jsx` | unit (component) | pass |
| Admin UI: Skill taxonomy — seed description read-only, Check (dry-run validation), save reports the re-embedded skill, 422 reasons, create, disabled under the lock | FE `pages/admin/taxonomy/SkillTaxonomyTab.spec.jsx` | unit (component) | pass |
| Error messages for 403 / 409 / 413 / 422 / 429 (with Retry-After) / 503 / 504 / no connection | FE `pages/admin/taxonomy/taxonomyRules.test.js` | unit | pass |
| Lock shows its holder; restore list includes the snapshot's own edit; edit snapshots name the edit; publisher named; profession categories for the edit form | AI `test_taxonomy_jobs.py::test_lock_shows_who_holds_it`, `test_taxonomy_edits.py::test_restore_dialog_lists_every_edit_it_undoes`, `::test_edit_routes`, `test_taxonomy_publish.py` (routes) | integration | pass |
| Admin UI, browser walkthrough (upload → validate → preview → cancel, override + reset, non-seed skill edit + restore, 409 and 422 cases, 100 MB client check) | 9c Part 8 checklist (TEST_LOG) | manual | 2026-10-16, 16/16 passed |

## LLM integration (12)

| Requirement | Tests | Type | Status |
|---|---|---|---|
| SI-3 one shared, provider-agnostic LLM client; disabled fallback; provider from settings | AI `test_llm.py::test_disabled_…`, `::test_build_provider_…`, `::test_the_default_client_in_tests_is_disabled` | unit | pass |
| Reliability: timeout (not retried), retries on 429 / 5xx with backoff and the provider's delay, clean failures | AI `test_llm.py::test_retries_…`, `::test_no_retry_…`, `::test_timeout_…`, `::test_retries_exhausted`, `::test_a_long_provider_retry_delay_…` | unit | pass |
| Global rate limiter (80 % of the project's RPM / TPM / RPD, Pacific day) and per-user daily quota; no overshoot under concurrency | AI `test_llm.py::test_per_user_daily_quota`, `::test_global_rpm_…`, `::test_daily_and_token_limits`, `::test_concurrent_calls_…`, `::test_pacific_day`, `::test_seconds_to_pacific_midnight` | integration | pass |
| Cache of identical requests (per user, 7 days); usage records and summary | AI `test_llm.py::test_text_call_is_recorded_…`, `::test_usage_summary_per_feature` | integration | pass |
| Structured output: JSON validated, one corrective retry, clean failure | AI `test_llm.py::test_invalid_json_…`, `::test_wrong_shape_then_valid`, `::test_invalid_twice_…` | unit | pass |
| **security / privacy** — no name, e-mail, phone, address, links or photo in the outgoing request | AI `test_llm.py::test_contact_details_never_leave_the_service` | unit | pass |
| **security** — prompt injection contained in delimited data blocks | AI `test_llm.py::test_prompt_injection_stays_inside_the_data_section` | unit | pass |
| **privacy** — consent withdrawal / account deletion deletes the user's cached outputs | AI `test_llm.py::test_consent_withdrawal_deletes_…`, `::test_status_usage_and_user_data_routes` | integration | pass |
| **privacy** — logs hold no prompts, responses or user ids (PyMongo command logging kept quiet) | AI `test_llm.py::test_logs_hold_no_prompt_response_or_user_id` | unit | pass |
| Gemini adapter request / response / errors (no network); tests cannot reach the real API | AI `test_llm.py::test_gemini_…`, `::test_tests_cannot_reach_the_real_provider` | unit | pass |
| Internal routes (status without the key, usage, user-data) | AI `test_llm.py::test_status_usage_and_user_data_routes` | integration | pass |
| Live provider smoke (opt-in) | AI `test_llm_live.py` (`-m llm_live`) | integration (real API) | not run (opt-in) |
| M4 FE-1 / FR6.1 CV assist (Generate / Improve for summary, experience, project) through Core and AI | AI `test_cv_assist.py`; Core `aiAssist.test.js::CV assist`; GW `aiRoute.test.js` | integration | pass |
| **privacy** — consent: exact free-tier text, explicit, current version only; no consent → nothing sent | Core `aiAssist.test.js::consent`, `::without consent nothing reaches AIServices`; FE `CvAssist.spec.jsx::consent` | integration + component | pass |
| **privacy** — withdrawal / account deletion delete cached AI outputs | Core `aiAssist.test.js::withdrawing…`, `::deleting the account…`; FE `AiConsentCard.spec.jsx` | integration + component | pass |
| **privacy** — a failed deletion goes on the retry list; the hourly retry deletes it and removes the entry; a later success clears it; entries past the cache lifetime are dropped | Core `aiAssist.test.js::failed cache deletions: retry list` (2) | integration | pass |
| **privacy** — only the needed facts sent; never name, e-mail, phone, address, links or photo | Core `aiAssist.test.js::facts come from the stored profile…`, `::the target entry keeps allowed fields only`; AI `test_cv_assist.py::test_only_the_needed_facts…`, `::test_route_requires_identity_and_refuses_contact_fields`; FE `cvAssistService.test.js` | integration + unit | pass |
| **truthfulness** — invented employer / skill / number / degree / certification / name flagged; real facts not flagged | AI `test_cv_assist.py::test_invented_…`, `::test_facts_from_the_input…`, `::test_aliases…`, `::test_regressions_from_the_real_manual_check`, `::test_a_capitalised_name…` | unit | pass |
| **truthfulness** — education status (completed / in progress + expected year / unknown) and experience status (current / past) reach the model; an in-progress or unknown degree described as completed ("graduate", "graduated", "holds", "alumnus") is flagged; "student … expected 2027" passes | Core `aiAssist.test.js::education status` (7 end-date cases), `::a current job is sent as current`, `::facts come from the stored profile…`; AI `test_cv_assist.py::test_an_in_progress_degree_described_as_completed_is_flagged`, `::test_education_status_reaches_the_model_and_the_summary_rules_are_v2` | unit + integration | pass |
| **truthfulness** — seniority words (senior, lead, expert, …) and years of experience ("5+ years", "over 2 years", "several years") not in the facts are flagged; wording the facts contain is kept | AI `test_cv_assist.py::test_seniority_and_years_of_experience_need_the_facts` | unit | pass |
| Summary prompt v2: 2–3 natural sentences, the 6–8 most relevant skills | AI `test_cv_assist.py::test_education_status_reaches_the_model_and_the_summary_rules_are_v2`; 12 Part 2 fix real call (TEST_LOG) | integration + manual | pass; 2026-10-17 real output: 3 sentences, 6 of 16 skills, no flags |
| **security** — instructions inside a CV stay data; a complying addition is flagged | AI `test_cv_assist.py::test_instructions_inside_a_cv…` | integration | pass |
| Review step: side by side, highlighted flags with reasons, Accept / Discard / Edit, nothing saved automatically | FE `CvAssist.spec.jsx::review step` | component | pass |
| Limit and outage messages (daily limit / busy / unavailable), text untouched | FE `CvAssist.spec.jsx::limits and outages…`; `cvAssistService.test.js`; Core `aiAssist.test.js` (error pass-through) | component + unit | pass |
| CV assist, real provider through the gateway (latency, tokens, usage records, no personal data sent) | 12 Part 2 manual check (TEST_LOG) | manual | 2026-10-17: 3 calls OK; no personal data in the outgoing text; 2 post-check false positives found and fixed. Fix (v2): "graduate" flagged in the old summary offline; one v2 summary (served from cache, made by the user's walkthrough): "student pursuing", no flags |
| Consent and review flow, browser walkthrough | 12 Part 2 checklist (TEST_LOG) | manual | pass — 2026-10-17, all 12 steps (incl. experience Generate / Improve); ran while c587fbb was hot-reloaded |
| In-progress degree with an end date → summary says in progress with the expected year | 12 Part 2 fix follow-up check (TEST_LOG) | manual | pass — 2026-10-17 (end date 2027-06) |

## Gateway and cross-cutting

| Requirement | Tests | Type | Status |
|---|---|---|---|
| SEC-3 / SDS §3.3.2 rate limits | GW `rateLimit.test.js`, `rateLimitConfig.test.js` (30 s per-test timeout: an app is built per case) | integration | pass |
| Body size limits and timeouts (413, 502, 504) | GW `limitsAndTimeouts.test.js` | integration | pass |
| Request IDs, helmet headers, CORS | GW `requestIdHeaders.test.js`; Core `requestId.test.js`; AI `test_request_id.py` | integration | pass |
| `X-Forwarded-For`, trust proxy | GW `forwarding.test.js` | integration | pass |
| Gateway, live | live check 04 | manual | 2026-10-12, 20/20 + 3 |
| **security** — `/internal/*` never reachable from outside | GW `internal.test.js`, `taxonomyRoutes.test.js`, `embeddingsRoute.test.js` | integration | pass |
| **security** — internal key checked in constant time, never logged | Core `internalAuth.test.js`; AI `test_internal_routes.py`, `test_core_client.py` | unit | pass |
| **security** — secrets, JWTs and credentials masked in logs | Core `mask.test.js`; AI `test_mask.py` | unit | pass |
| **security** — admin identity only from the verified JWT; spoofed `created_by` / `actor` ignored | Core `adminTaxonomy.test.js`; AI route tests in `test_taxonomy_uploads.py`, `test_taxonomy_publish.py`, `test_taxonomy_edits.py::test_edit_routes` (spoofed fields asserted absent) | integration | pass |
| **security** — ZIP safety (zip-slip, symlinks, bombs, entry counts) | AI `test_taxonomy_uploads.py::rejected uploads` | unit | pass |
| **data integrity** — tests never touch real data files | AI `tests/conftest.py` session guard (fails the run if any `app/data/*.json` changes) | unit | pass |
| **data integrity** — atomic publish, rollback, crash recovery, snapshot SHA-256 manifest | AI `test_taxonomy_publish.py` | integration | pass |
| **data integrity** — publish → restore leaves real data identical | 9c Part 4 manual check (12 measures), Part 5 and Part 8 walkthrough (file SHA-256, index state hash vs an independent backup) | manual | 2026-10-15 / 2026-10-16, identical |

## Evaluations

| Evaluation | Location | Data | Result |
|---|---|---|---|
| Benchmark v1 — model and text selection | `docs/evaluation/embedding-benchmark-2026-10-13/` | 245 labelled pairs | bge-small + description text: AUC 0.996, Recall@5 0.720 → chosen |
| Benchmark v2 — hard negatives, threshold | `docs/evaluation/embedding-benchmark-2026-10-14/` | 337 pairs, 92 hard negatives | bge-small AUC vs hard 0.990, Thr@P95 0.733, recall 0.94 → threshold 0.73; bge-small kept over the report's automatic MiniLM recommendation |
| Benchmark v3 — ESCO phrase / knowledge skills | `AIServices/eval/embeddings_v3/results/` | 153 pairs, 70 / 30 dev / held-out | held-out AUC vs hard: label only 0.985, first sentence 0.903, full description 0.892; guardrail not met → label-only ESCO text, single 0.73 threshold |
| Mixed threshold 0.61 (rejected) | 09b2 Part 4 | real role skills, web vs chef profile | 60.4 % vs 60.8 % credited → rejected |
| Background credit check | `AIServices/eval/background_credit_rate.py` | real index, chef vs web profile | 3.0 % vs 12.2 % → pass; 2026-10-16 (130 roles): 3.2 % vs 12.9 % → pass |
| Role-skill description coverage | `AIServices/eval/role_skill_coverage.py` | real professions | distinct 12.0 % → 20.2 %, occurrences 25.9 % → 38.2 % |
| Learning-path structure (Module 6) | `AIServices/eval/learning_paths/results/structure_eval.md` | 24 profiles, best match each | all 5 rules hold for 24 / 24 |
| Learning-path manual review (Module 6) | `AIServices/eval/learning_paths/results/manual_review_summary.md` | 23 recommendations, 5 paths, real Gemini | exists 82.6 %, relevant 87.0 %; without freeCodeCamp 90.5 % / 95.2 %; hours not recorded |
