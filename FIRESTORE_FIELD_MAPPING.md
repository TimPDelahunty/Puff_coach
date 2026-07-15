# Firestore Migration Field Mapping

Date: 2026-07-15

Scope:
- CURRENT document: meal_plans/{date}
- NEW canonical document: users/{userId}/weeklyPlans/{weekId}

Sources used for current schema behavior:
- Save path and stored top-level fields in [firestore.py](firestore.py#L135-L167)
- Read path by date ID in [firestore.py](firestore.py#L283-L325)
- Formatting assumptions for daily fields in [main.py](main.py#L633-L865)
- Prompt-required meal/macros naming in [prompts/dietician.txt](prompts/dietician.txt#L397-L413)

---

## 1) Field-by-field mapping (top-level document)

| Field name | Current location | New location | Transformation required | Migration risk |
|---|---|---|---|---|
| Document ID | meal_plans/{date} where {date}=YYYY-MM-DD | users/{userId}/weeklyPlans/{weekId} | Derive weekId from week_start if present; else compute Monday from {date}. Recommended format: YYYY-Www or YYYY-MM-DD (week start). | Medium (date docs may not map 1:1 to week docs if multiple generations per week). |
| created_at | meal_plans/{date}.created_at | users/{userId}/weeklyPlans/{weekId}.generatedAt | Rename field and preserve timestamp. | Low |
| week_start | meal_plans/{date}.week_start | users/{userId}/weeklyPlans/{weekId}.weekStartDate | Rename to explicit date field. Add weekEndDate = +6 days. | Low |
| meal_plan | meal_plans/{date}.meal_plan | Split: weeklyPlans/{weekId} + weeklyPlans/{weekId}/days/{date} + weeklyPlans/{weekId}/shoppingLists/current | Decompose nested payload into normalized week/day/shopping docs. | High (largest structural change). |
| days (legacy duplicate) | meal_plans/{date}.days | weeklyPlans/{weekId}/days/{date} | Move array items into day docs keyed by date; synthesize date when missing via weekStartDate + day name index. | High (missing/variant day/date fields). |
| shopping_list (legacy duplicate) | meal_plans/{date}.shopping_list | weeklyPlans/{weekId}/shoppingLists/current.itemsByCategory | Move map into dedicated shopping list doc. Normalize category names. | Medium |
| weekly_overview (legacy duplicate) | meal_plans/{date}.weekly_overview | users/{userId}/weeklyPlans/{weekId}.overview | Rename field; keep content. | Low |
| weekly_totals (legacy duplicate) | meal_plans/{date}.weekly_totals | users/{userId}/weeklyPlans/{weekId}.weeklyTotals | Rename + normalize macro key names. | Medium (key inconsistency risk). |

---

## 2) Mapping for nested weekly payload fields

Assumption: current nested structure lives in meal_plans/{date}.meal_plan.

| Field name | Current location | New location | Transformation required | Migration risk |
|---|---|---|---|---|
| days[] | meal_plan.days[] | weeklyPlans/{weekId}/days/{YYYY-MM-DD} | Explode array into one document per day. | High |
| shopping_list | meal_plan.shopping_list | weeklyPlans/{weekId}/shoppingLists/current.itemsByCategory | Move into separate doc; preserve ingredient rows. | Medium |
| weekly_overview | meal_plan.weekly_overview | weeklyPlans/{weekId}.overview | Promote to week doc. | Low |
| weekly_totals | meal_plan.weekly_totals | weeklyPlans/{weekId}.weeklyTotals | Promote + normalize naming. | Medium |
| (if present) metadata fields | meal_plan.* (non-day, non-shopping, non-totals) | weeklyPlans/{weekId}.metadata | Keep unknown keys under metadata for safety during first migration. | Medium |

---

## 3) Mapping for day-level fields (within days[])

| Field name | Current location | New location | Transformation required | Migration risk |
|---|---|---|---|---|
| day_name / day / weekday | meal_plan.days[i].day_name (or day/weekday variants) | weeklyPlans/{weekId}/days/{date}.dayName | Coalesce variants into dayName. | Medium |
| date | meal_plan.days[i].date | weeklyPlans/{weekId}/days/{date}.date | If missing, compute from weekStartDate + dayName. | High (wrong date if day labels are inconsistent). |
| training_type / training / session_type | meal_plan.days[i].training_type (or variants) | weeklyPlans/{weekId}/days/{date}.training.type | Coalesce variants into canonical training.type. | Medium |
| daily_targets | meal_plan.days[i].daily_targets | weeklyPlans/{weekId}/days/{date}.dailyTargets | Normalize macro names to calories/protein_g/carbohydrates_g/fat_g. | Medium |
| daily_totals (if present) | meal_plan.days[i].daily_totals | weeklyPlans/{weekId}/days/{date}.dailyTotals | Keep if present; else compute from meals during migration or post-migration job. | Medium |
| meals | meal_plan.days[i].meals | weeklyPlans/{weekId}/days/{date}.meals (map by meal slot) | Normalize list/dict variants into map keyed by slot. | High |
| fueling strategy text | meal_plan.days[i].fueling_explanation / fueling_strategy / strategy / coach_note / notes / explanation | weeklyPlans/{weekId}/days/{date}.fuelingStrategy | Coalesce variant keys into single field. | Medium |

---

## 4) Mapping for meal-level fields (inside day.meals)

| Field name | Current location | New location | Transformation required | Migration risk |
|---|---|---|---|---|
| meal slot key | day.meals.breakfast, lunch, etc OR day.meals[] | days/{date}.meals.{slot} | Convert list to slot map where required; preserve order index if slot unknown. | High |
| meal_name / name / title | day.meals[slot].meal_name (or name/title) | days/{date}.meals.{slot}.name | Coalesce naming variants. | Medium |
| ingredients[] | day.meals[slot].ingredients[] | days/{date}.meals.{slot}.ingredients[] | Preserve rows; enforce each row has name + quantity + unit/string quantity. | Medium |
| ingredient name variants | ingredient.item/name/food/ingredient/description | ingredient.name | Coalesce to ingredient.name. | Medium |
| ingredient quantity variants | ingredient.quantity_g_ml/quantity/amount/grams/serving | ingredient.quantity | Coalesce to quantity string; optional split to value+unit later. | Medium |
| calories | day.meals[slot].calories or kcal | days/{date}.meals.{slot}.macros.calories | Normalize to numeric kcal. | Medium |
| protein variants | day.meals[slot].protein_g/protein/protein_grams | days/{date}.meals.{slot}.macros.protein_g | Normalize key + numeric value. | Medium |
| carbohydrate variants | day.meals[slot].carbohydrates_g/carbs_g/carbohydrates/carbs/carbohydrate_g | days/{date}.meals.{slot}.macros.carbohydrates_g | Normalize key + numeric value. | Medium |
| fat variants | day.meals[slot].fat_g/fat/fats | days/{date}.meals.{slot}.macros.fat_g | Normalize key + numeric value. | Medium |
| purpose / The Plate text (if present) | meal payload optional text fields | days/{date}.meals.{slot}.purpose and plateDescription | Keep both if present; optional parse from structured ingredients not required in migration v1. | Low |

---

## 5) Fields to keep, remove, and add

### Keep (with canonical naming)
- created_at -> generatedAt
- week_start -> weekStartDate
- weekly_overview -> overview
- weekly_totals -> weeklyTotals
- days/day-level training + targets + meals
- shopping_list content (moved to shopping list subdocument)
- fueling strategy text (single canonical field)

### Remove (or stop writing)
- Top-level duplicate copies in meal_plans doc:
  - days
  - shopping_list
  - weekly_overview
  - weekly_totals
- Ambiguous alias fields after migration complete:
  - protein, carbs, fat (keep only protein_g, carbohydrates_g, fat_g)
  - day/day_name/weekday variants (keep only dayName)
  - training/training_type/session_type variants (keep only training.type)
- Using date-based document ID as a weekly identity surrogate.

### Missing fields needed for AI coach (must add)

At weeklyPlans/{weekId} level:
- status (draft, active, archived)
- generatedByModel (model name/version)
- promptVersion
- generationId (link to generation history)
- planVersion (increment on regenerate/edit)
- locked (bool) and lockReason
- nutritionTargetSnapshot (week-level frozen target)
- preferenceSnapshot (week-level frozen user prefs)
- trainingSnapshotRef or embedded summary

At day level (days/{date}):
- training.load (low/medium/high or numeric)
- training.sessionWindow (AM/PM/time)
- adherence (planned, completed, skipped)
- recoveryMarkers (sleep, soreness, readiness) for next-day tuning

At user scope (outside weeklyPlans, required for coach behavior):
- users/{userId}/preferences/{profileId}
- users/{userId}/nutritionTargets/{targetId}
- users/{userId}/trainingPlans/{cycleId}
- users/{userId}/favoriteMeals/{mealId}
- users/{userId}/dislikedMeals/{mealId}
- users/{userId}/generationHistory/{generationId}

---

## 6) Migration risk hotspots (priority order)

1. Day/date reconstruction
- Risk: Some days may lack explicit date.
- Impact: wrong day documents or duplicate days.
- Mitigation: derive from weekStartDate + weekday map; quarantine unresolved rows.

2. Macro key inconsistency
- Risk: Multiple aliases (protein vs protein_g, carbs vs carbohydrates_g).
- Impact: broken totals, inconsistent analytics.
- Mitigation: canonicalization map during migration and validation reports.

3. Meals structure variance (dict vs list)
- Risk: slot identity loss when meals are arrays.
- Impact: reduced UI quality and coach reasoning.
- Mitigation: slot inference using known meal names/order; preserve original index.

4. Duplicate top-level vs nested mismatch
- Risk: meal_plans doc has both top-level and nested values that can diverge.
- Impact: uncertain source of truth.
- Mitigation: precedence rule: nested meal_plan.* first, then top-level fallback; log conflicts.

5. Week identity collisions
- Risk: multiple current docs map to same weekId.
- Impact: overwrite risk.
- Mitigation: choose latest as active; move others to weeklyPlans/{weekId}/revisions/{revisionId}.

---

## 7) Recommended canonical NEW weekly plan shape (summary)

users/{userId}/weeklyPlans/{weekId}
- weekStartDate
- weekEndDate
- generatedAt
- status
- overview
- weeklyTotals
- nutritionTargetSnapshot
- preferenceSnapshot
- trainingSnapshotRef
- generationId
- generatedByModel
- promptVersion
- planVersion

Subcollections:
- days/{YYYY-MM-DD}
- shoppingLists/current
- revisions/{revisionId} (optional)

---

## 8) Migration acceptance checks

- Every migrated week has 7 day docs or explicit missing-day flags.
- Daily macro totals are numeric and present (computed if absent).
- Every meal macro uses canonical keys: protein_g, carbohydrates_g, fat_g.
- Shopping list categories are preserved and non-empty where source had data.
- No unresolved key aliases remain in canonical docs.
