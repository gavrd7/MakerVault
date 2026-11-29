"""Version-scoped native feature capability contract for the MakerVault editor.

A draft editor can store an annotation before its native exporter exists.
Never advertise a native feature as supported merely because the upstream
slicer has a similar tool. Only reviewed real-engine fixtures may upgrade
a feature to verified.
"""

FEATURES = {
    "colour_paint": "Colour painting",
    "support_paint": "Support painting",
    "seam_paint": "Seam painting",
    "fuzzy_skin_paint": "Selective fuzzy skin painting",
    "variable_layer_profile": "Variable layer height",
}

# No native surface painting exporter has passed a pinned-binary fixture yet.
# Orca's editor is ready for draft-only testing; other formats are not.
ORCA_DRAFT_VERSIONS = frozenset({"2.4.2", "2.5.0"})


def native_capabilities(engine, version):
    if engine == "orcaslicer" and version in ORCA_DRAFT_VERSIONS:
        state = "draft_only"
        reason = ("Editable in MakerVault drafts; native Orca export is not "
                  "yet verified, so these edits cannot be sliced.")
    elif engine == "cura":
        state = "incompatible"
        reason = ("No accurate native conversion is implemented for this Cura "
                  "adapter. Preserve the edit and use a compatible, verified "
                  "engine when available.")
    else:
        state = "unverified"
        reason = ("This engine/version has no verified native conversion for "
                  "these annotations. Try the OrcaSlicer editor for draft "
                  "work; native slicing is still pending.")
    result = {key: {"status": state, "reason": reason} for key in FEATURES}
    if engine == "prusaslicer" and version == "2.9.7":
        result["colour_paint"] = {
            "status": "test_only",
            "reason": ("Prusa 2.9.7 MMU native front-wall paint has passed independent "
                       "T1–T4 single-swatch and T1-front/T2-back two-swatch "
                       "G-code deposition audits with a T0 base and native wipe "
                       "tower. Unsupported masks, arbitrary mixed edits, XL/INDX "
                       "surface paint and physical printer submission remain blocked; offline "
                       "G-code qualification does not permit printer start."),
        }
        result["seam_paint"] = {
            "status": "test_only",
            "reason": ("Prusa 2.9.7 supports one fingerprinted upright vertical "
                       "seam enforcer on the front, back, left or right face "
                       "for offline native slicing. Non-front directions use "
                       "a temporary random native seam process and require "
                       "per-face moving-extrusion spatial G-code auditing. "
                       "Multiple patches, seam blockers and unqualified "
                       "mixed edits remain blocked; physical printer start "
                       "is not established by a native CLI slice."),
        }
        result["support_paint"] = {
            "status": "verified",
            "reason": ("Prusa 2.9.7 native support enforcer and blocker masks passed "
                       "genuine worker G-code audits, including three separated "
                       "single-material models with one painted support enforcer "
                       "and zero support deposited in unpainted neighbours. "
                       "One upright single-material model may combine a manual "
                       "support enforcer with selective fuzzy paint on entirely "
                       "different source faces: genuine native 2.9.7 G-code "
                       "independently verified both effects. A single native "
                       "MMU T1-painted complete wall can additionally combine "
                       "one disjoint downward manual support enforcer with real "
                       "T0/T1 purge and moving-support G-code audits. Other "
                       "multi-tool support combinations remain unqualified."),
        }
        result["fuzzy_skin_paint"] = {
            "status": "verified",
            "reason": ("Native Prusa 2.9.7 selectively altered external walls without "
                       "changing the unpainted neighbour in a genuine two-object "
                       "G-code comparison. Supports one or two upright unscaled "
                       "single-material models, exactly one painted in two-model "
                       "jobs. A single upright model additionally supports "
                       "non-overlapping manual support enforcers and selective "
                       "fuzzy exterior facets under the audited native combination. "
                       "Other overlapping or mixed-native edits remain unqualified."),
        }
        result["variable_layer_profile"] = {
            "status": "verified",
            "reason": ("PrusaSlicer 2.9.7 native per-object ranges passed real-binary "
                       "G-code Z-step acceptance, including two independent "
                       "models retaining separate layer schedules. Currently up "
                       "to two upright, unscaled, non-elevated single-material "
                       "models without unqualified native combinations."),
        }
    if engine == "crealityprint" and version.startswith("7.3."):
        result["colour_paint"] = {
            "status": "test_only",
            "reason": ("Creality native 3MF colour-painted facets can be sliced "
                       "on one object using two assigned CFS filaments. Confirm "
                       "real toolpath colour boundaries before considering the "
                       "physical test complete."),
        }
        for key, title in (
            ("support_paint", "Support"),
            ("seam_paint", "Seam"),
            ("fuzzy_skin_paint", "Selective fuzzy skin"),
            ("variable_layer_profile", "Variable layer height"),
        ):
            result[key] = {
                "status": "test_only",
                "reason": (title + " native export is experimental for one "
                           "Creality 7.3.x colour-painted CFS model with two "
                           "assigned filaments. Inspect generated G-code; "
                           "ordinary single-filament Creality slicing and "
                           "printer submission are not approved for this mode."),
            }
    if engine == "snapmakerorca" and version == "2.4.1":
        result["seam_paint"] = {
            "status": "test_only",
            "reason": ("Unmodified Snapmaker Orca 2.4.1 U1 with random native "
                       "seam preference put 79 of 80 sampled first outer-wall "
                       "starts on the fingerprinted front seam enforcer. "
                       "One upright, unscaled single-material model and one "
                       "front vertical source patch only; all saved output "
                       "must pass a per-layer spatial G-code audit. Other "
                       "other seam faces remain unqualified; printer submission requires an explicit hardware-unverified acknowledgement."),
        }
        result["support_paint"] = {
            "status": "test_only",
            "reason": ("Official unchanged Snapmaker Orca 2.4.1 U1 produced "
                       "1,079 source-region support-E paths below the painted "
                       "overhang and zero on the identical plain control. "
                       "One upright single-filament enforcer-painted model "
                       "using native manual support settings; U1 printer submission is explicitly acknowledged and unverified."),
        }
        result["fuzzy_skin_paint"] = {
            "status": "test_only",
            "reason": ("Official U1 produced 3,283 short native outer-wall "
                       "paths on the painted face and zero on its opposite face. "
                       "One upright unscaled single-filament model, "
                       "native painted-only fuzzy mode; owner-acknowledged U1 printer submission is optional and not hardware-validated."),
        }
        result["colour_paint"] = {
            "status": "test_only",
            "reason": ("Official unchanged Snapmaker Orca 2.4.1 U1 sliced one "
                       "MakerVault 3MF component-colour model with actual T0–T3 "
                       "model-region deposition. Only fingerprinted V2 polygon "
                       "masks, one base model, two to four independently selected "
                       "native head profiles and offline output are qualified. "
                       "Other edit combinations remain gated; the selected U1 may receive output only after explicit acknowledgement of missing hardware validation."),
        }
        result["variable_layer_profile"] = {
            "status": "verified",
            "reason": ("Official unchanged Snapmaker Orca 2.4.1 U1 native binary "
                       "deposited exact 0.12 mm and 0.24 mm Z increments from "
                       "MakerVault's shared 3MF layer ranges. One upright "
                       "unscaled single-material model only, with required "
                       "post-slice layer-height audit; physical printer "
                       "submission is available with explicit owner acknowledgement, but physical behaviour remains unverified."),
        }
    if engine == "orcaslicer" and version == "2.5.0":
        result["fuzzy_skin_paint"] = {
            "status": "test_only",
            "reason": ("Painted-only fuzzy skin facets can be tested offline on a "
                       "single upright Orca 2.5.0 object. Inspect texture paths "
                       "before any printer submission."),
        }
        result["seam_paint"] = {
            "status": "test_only",
            "reason": ("Native seam enforcer/blocker facets are available for offline "
                       "single-object Orca 2.5.0 tests. Confirm actual seam "
                       "placement before printer submission."),
        }
        result["support_paint"] = {
            "status": "test_only",
            "reason": ("Support enforcer/blocker export is available for offline "
                       "single-object Orca 2.5.0 tests. Printer submission is "
                       "blocked until native supports are validated."),
        }
        result["variable_layer_profile"] = {
            "status": "test_only",
            "reason": ("Native Orca layer_config_ranges export is enabled for offline "
                       "single-model test slices. Printer upload is disabled until "
                       "real G-code layer transitions are verified."),
        }
    return result


def annotated_features(plates):
    """Identify used annotations; never treat an empty edit container as active."""
    used = set()
    for plate in plates:
        for item in plate.get("objects", []) if isinstance(plate, dict) else []:
            if not isinstance(item, dict):
                continue
            for key in FEATURES:
                value = item.get(key)
                if not isinstance(value, dict):
                    continue
                if value.get("regions") or value.get("faces") or value.get("bands"):
                    used.add(key)
    return sorted(used)


def native_compatibility_errors(engine, version, plates):
    caps = native_capabilities(engine, version)
    return [
        {"feature": key, "label": FEATURES[key], **caps[key]}
        for key in annotated_features(plates)
        if caps[key]["status"] != "verified"
    ]
