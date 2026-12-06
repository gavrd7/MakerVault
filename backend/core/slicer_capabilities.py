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



def native_capabilities(engine, version, *, reviewed_anycubic_native=False,
                        reviewed_anycubic_features=None):
    if engine == "orcaslicer" and version:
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
    if engine == "prusaslicer" and version:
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
    if engine == "crealityprint" and version:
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
    if engine == "anycubicslicernext" and version == "2.0.0.7":
        # Actual native CLI on checksum-pinned diagnostic runtime:
        # T0-T3 source-local colour deposits, layer-height 0.10/0.30 mm
        # bands, seam toolpath changes, fuzzy geometry, and support enforcer
        # extrusion. Pending official binary provenance and per-job audits,
        # these are explicit offline test abilities, not hardware approval.
        reasons = {
            "colour_paint": (
                "Native Kobra X 2.0.0.7 four-tool model-local colour deposits and "
                "separate independently painted two-model toolpaths passed real "
                "offline G-code tests, including one scoped per-object infill "
                "setting. Logical tools are not physical ACE slot addresses."),
            "support_paint": (
                "Native Kobra X 2.0.0.7 painted support enforcers generate "
                "support extrusion. In an automatic-support A/B, blocking "
                "both overhang wings removed both supports, while mixed "
                "enforcer/blocker facets preserved the permitted wing. "
                "Two upright, independently two-colour models with disjoint logical tools and manual enforcers have scoped offline support; other multi-model combinations remain unqualified."),
            "seam_paint": (
                "Native seam-painted facets caused measured toolpath changes "
                "with colour and variable layer heights. Precise per-face seam "
                "location and blocker fidelity require separate production audits."),
            "fuzzy_skin_paint": (
                "Selective fuzzy painting changed native regional toolpath counts "
                "and retained multi-colour model deposition. Localized texture "
                "placement and physical finish require further qualification."),
            "variable_layer_profile": (
                "Native layer ranges generated actual 0.10 and 0.30 mm positive-E "
                "Z steps. Two independently painted models also passed "
                "different 0.10/0.30 and 0.30/0.10 mm schedules only "
                "with the prime tower explicitly disabled; enabling "
                "the tower fails native CLI validation 205."),
        }
        for feature, detail in reasons.items():
            result[feature] = {"status":"test_only", "reason":detail}
    if (engine == "anycubicslicernext" and version != "2.0.0.7"
            and reviewed_anycubic_native is True):
        # Official exact-version feature evidence is checked independently by
        # the authenticated installer, backend and isolated native worker.
        # Runtime permissions remain limited to validated offline 3MF
        # workflows; this is never printer/ACE submission approval.
        native_names = {
            "colour_paint": "colour_painting",
            "support_paint": "support_painting",
            "seam_paint": "seam_painting",
            "fuzzy_skin_paint": "fuzzy_painting",
            "variable_layer_profile": "variable_layers",
        }
        evidence = reviewed_anycubic_features if isinstance(
            reviewed_anycubic_features, dict) else {}
        for feature, native_name in native_names.items():
            passed = evidence.get(native_name) == "passed"
            result[feature] = {
                "status": "test_only" if passed else "unverified",
                "reason": (
                    "This installed Anycubic executable has independently "
                    "passed reviewed native " + native_name.replace("_", " ") +
                    " G-code acceptance. Offline painting is available "
                    "subject to validated project combinations; physical "
                    "ACE mapping is not established."
                    if passed else
                    "This installed Anycubic version has not passed independent "
                    "native " + native_name.replace("_", " ") +
                    " G-code effect qualification. Painting remains editable "
                    "as a draft, not approved for native slicing."),
            }
    if engine == "snapmakerorca" and version:
        for key, reason in {
            "seam_paint": "Paint seam enforcers and blockers on upright models, including models rotated on the bed. Seam enforcers can share a model with support and texture painting, height bands or plate-space cutters. MakerVault checks outer-wall starts on the base material.",
            "support_paint": "Paint upright models independently. Use enforcers for manual supports or blockers for automatic supports. Separate horizontal ledges on one upright model can carry opposing masks. Support and fuzzy enforcers can share a two-colour model with native volumes.",
            "fuzzy_skin_paint": "Paint texture on upright, unscaled models. MakerVault checks the texture paths in the selected region after slicing.",
            "colour_paint": "Assign two to four native head profiles. Painted and unpainted models can share a plate of up to twelve separately placed models. Each model is checked for its assigned materials.",
            "variable_layer_profile": "Apply height bands to upright, unscaled models. MakerVault checks extrusion heights separately on each footprint. For multi-tool plates with different layer schedules, disable the prime tower.",
        }.items():
            result[key] = {"status": "verified" if key == "variable_layer_profile" else "test_only", "reason": reason}
    if engine == "elegooslicer" and version:
        result["colour_paint"] = {
            "status": "test_only",
            "reason": ("The unchanged official Elegoo 1.5.3.5 CC2 binary has deposited "
                       "all four logical CANVAS tools on separate source-verified models "
                       "and on one V2 facet-painted cube. MakerVault validates owned "
                       "filament slots and source-local positive-E output, not simply "
                       "tool selections or purge tower moves. Per-face paint-boundary "
                       "fidelity, arbitrary mixed edits and physical four-spool CANVAS "
                       "feeding still require separate qualification."),
        }
        result["seam_paint"] = {
            "status": "test_only",
            "reason": ("Fingerprint-verified V2 seam enforcers and blockers on an upright native "
                       "Elegoo 1.5.3.5 source model. The original user-painted "
                       "3MF facets and unchanged official slicer are used on "
                       "ALL FOUR model sides; no synthetic enforcer surfaces "
                       "or G-code toolpath rewrites are needed. The official "
                       "CC2 machine specifies extruder_offset=0x1.5, and "
                       "upstream GCode::point_to_gcode subtracts it from "
                       "nozzle/model XY. Previous apparent left/back misses "
                       "were caused by assessing carriage XY against model "
                       "bounds and accidentally skipping front-edge first "
                       "wall moves. Official source-local native G-code "
                       "verifies front, back and right; the unmodified left "
                       "source also passes when the correct native printer "
                       "offset is applied. Every production job must independently "
                       "pass strict first-positive-E outer-wall verification "
                       "in nozzle/model coordinates before G-code storage. "
                       "The official random-mode native blocker A/B passes on "
                       "all four CC2 sides, and partial-height enforcers pass "
                       "50/50 painted layers on each side. Enforcer verification "
                       "uses original patch intersections at each deposited Z, "
                       "not unpainted layers. K1 full-face tests pass 89/89 on "
                       "each side; K2 requires a separate upstream cut-range "
                       "compatibility restriction. Partial blockers on all four faces "
                       "pass with at most one blocked start in 50 layers; mixed "
                       "opposing masks pass 89/89 enforced starts and zero blocked "
                       "starts. All production masks use actual-Z region auditing. "
                       "Two-tool CANVAS colour plus seam passed 89/89 enforced base-tool "
                       "starts with retained painted-face deposition. Physical delivery "
                       "remains separately unqualified."),
        }
        result["fuzzy_skin_paint"] = {
            "status": "test_only",
            "reason": ("Single upright, unscaled native 1.5.3.5 Elegoo model "
                       "with one vertical fuzzy-skin patch region. Source-local "
                       "short outer-wall segments are audited in nozzle/model coordinates. "
                       "Official CC2 Painted only native G-code yielded 3,854 "
                       "short painted segments, 43 short unpainted segments and "
                       "300 long smooth exterior segments. Classic displacement "
                       "and Arachne displacement, extrusion and combined passed. "
                       "Every slice must pass source-local verification; broader "
                       "combined edits and physical texture remain unqualified. Native A/B "
                       "also verifies single-material support/fuzzy and seam/fuzzy "
                       "enforcer pairs, with independent production audits. Two-tool "
                        "CANVAS colour plus fuzzy also passed localized native A/B "
                        "with 3,867 texture segments and unchanged painted-face deposition."),
        }
        result["support_paint"] = {
            "status": "verified",
            "reason": ("Official Elegoo 1.5.3.5 CC2 G-code A/B verifies an isolated "
                       "single-model manual support enforcer and automatic blocker. "
                       "On the blocker fixture, support beneath the blocked left "
                       "ledge dropped from 1,703 positive-E moves to zero, while "
                       "1,808 support moves remained beneath the unblocked right "
                       "ledge. Each production job verifies source-local native "
                       "support effects before retaining G-code. Two independently "
                       "positioned manual-support models also passed official "
                       "1.5.3.5 native acceptance, with 432 positive-E support "
                       "moves and 201 source-model wall moves per model, and "
                       "have a separate strictly validated worker contract and "
                       "per-source post-slice audits. Mixed enforcer/blocker "
                       "masks and most mixed editing modes remain unqualified. "
                       "One isolated two- or four-colour "
                       "CANVAS model with a disjoint manual support enforcer "
                       "passed official native G-code A/B, including 1,736 "
                       "support moves beneath the marked underside and none "
                       "beneath the unmarked control. These are admitted via "
                       "an exact-version, two-/four-filament worker contract "
                       "and audited again on every generated slice. Broader "
                       "paint masks and physical support quality remain unqualified."),
        }
        result["variable_layer_profile"] = {
            "status": "verified",
            "reason": (
                "Official unchanged Elegoo 1.5.3.5 native CC2 real-G-code acceptance "
                "proved two independent 0.12 mm and 0.24 mm deposited layer bands. "
                "MakerVault verifies the requested layer steps in native G-code before "
                "storage. Only one upright, unscaled, non-elevated single-material "
                "object, optionally with exactly one qualified support, seam or fuzzy "
                "enforcer mask, has this approval. Real native 1.5.3.5 G-code "
                "verified 534 painted support moves, 104/104 enforced seam starts "
                "and 4,478 localized fuzzy segments while retaining 40 positive-E "
                "0.12 mm and 19 positive-E 0.24 mm layer steps. Multiple masks, "
                "native modifier volumes and multi-tool layering remain separately unqualified."
            ),
        }
    if engine == "orcaslicer" and version and version != "2.4.2":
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
    # Historical real-binary evidence is not proof for a different release.
    # Alternate versions may attempt the same native contracts, with the
    # existing per-job output audits, but must not inherit verified status.
    evidence_versions = {"prusaslicer": "2.9.7", "snapmakerorca": "2.4.1",
                         "elegooslicer": "1.5.3.5"}
    if engine in evidence_versions and version != evidence_versions[engine]:
        for entry in result.values():
            if entry["status"] == "verified":
                entry["status"] = "test_only"
                entry["reason"] = ("Native contract available for this release; "
                                   "exact-release acceptance remains outstanding. "
                                   + entry["reason"])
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
