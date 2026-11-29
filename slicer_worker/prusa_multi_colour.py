"""Signed independent native Prusa colour ModelPart and G-code audits.

Separate models may own distinct material masks, but the worker must never
accept a combined file merely because each ModelPart contains paint tags.
Revalidate each object's complete signed source and compare positive-E
external walls and applicable native MMU purges against the combined G-code.
"""
import copy
import io
import math
import zipfile
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET

from .prusa_material_validation import (
    MODEL, CONFIG, TOWER, PAINT, validate_prusa_material_candidate)
from .prusa_3mf_validation import LAYER_RANGES
from .prusa_vendor_profiles import validate_flat_prusa_preset
from .prusa_colour_gcode_audit import (
    NS, WORD, PAINTED_STATES, _wall_regions)
from .runner import WorkerError

PARTS=frozenset((MODEL,CONFIG,"[Content_Types].xml","_rels/.rels",TOWER))


def inspect_prusa_multi_colour(project, *, printer_ini, tower):
    """Revalidate each distinct signed object as an isolated native candidate.

    Complete walls retain their existing audit. Split vertical masks use
    the same source-plane polygon test as the single-model brush route.
    """
    if not isinstance(project,bytes) or not 0<len(project)<=32*1024*1024:
        raise WorkerError("Invalid independent Prusa painted archive.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            infos=archive.infolist()
            expected_parts=PARTS if tower is not None else PARTS-{TOWER}
            if any(entry.filename==LAYER_RANGES for entry in infos):
                if tower is not None:
                    raise ValueError("Native MMU painted layers are not qualified.")
                expected_parts=expected_parts|{LAYER_RANGES}
            if (len(infos)!=len(expected_parts) or
                    {part.filename for part in infos}!=expected_parts or
                    any(part.is_dir() or part.file_size<=0 or
                        part.file_size>(80*1024*1024 if part.filename==MODEL else 65536)
                        for part in infos)):
                raise ValueError("Unexpected or oversized Prusa multi-colour archive parts.")
            parts={name:archive.read(name) for name in expected_parts}
        for name in (MODEL,CONFIG):
            if b"<!" in parts[name] or b"\0" in parts[name]:
                raise ValueError("Unsafe native Prusa multi-colour XML.")
        root=SafeET.fromstring(parts[MODEL])
        cfg=SafeET.fromstring(parts[CONFIG])
        resources=root.find(NS+"resources")
        build=root.find(NS+"build")
        objects=cfg.findall("./object")
        ids=[str(i+1) for i in range(len(objects))]
        if (resources is None or build is None or not 1<=len(objects)<=200 or
                len(resources)!=len(objects) or len(build)!=len(objects) or
                [obj.get("id") for obj in resources]!=ids or
                [node.get("id") for node in objects]!=ids or
                [part.get("objectid") for part in build]!=ids):
            raise ValueError("Multiple native painted ModelParts are not isolated.")
        from .prusa_semantic_view import CHANNELS
        semantic_headers={key:header for key,(header,_) in CHANNELS.items()}
        headers=root.findall(NS+"metadata")
        metadata=[node.get("name") for node in headers]
        if (metadata.count("slic3rpe:MmPaintingVersion")!=1 or
                len(set(metadata))!=len(metadata) or
                any(name not in ({"slic3rpe:MmPaintingVersion",
                                  "slic3rpe:Version3mf"} |
                                 set(semantic_headers.values()))
                    for name in metadata) or
                any(node.get("name") in semantic_headers.values() and
                    (node.attrib!={"name":node.get("name")} or node.text!="2")
                    for node in headers)):
            raise ValueError("Unqualified multi-object paint metadata.")
        layer_root=SafeET.fromstring(parts[LAYER_RANGES]) if LAYER_RANGES in parts else None
        if layer_root is not None and (layer_root.tag!="objects" or layer_root.attrib):
            raise ValueError("Unexpected native Prusa layer configuration.")
        layer_by_id={}
        if layer_root is not None:
            for node in layer_root:
                key=node.get("id")
                if (node.tag!="object" or not key or key in layer_by_id or
                        key not in ids):
                    raise ValueError("Invalid native painted layer owner.")
                layer_by_id[key]=node
        receipt=[]
        semantic_projects={}
        for index in range(len(objects)):
            # Reconstruct a single signed candidate with no other printable
            # resources. The existing material validator checks every 3MF
            # facet, native volume, asset and palette extrusion binding.
            single=copy.copy(root)
            signed_faces=resources[index].findall(
                "./"+NS+"mesh/"+NS+"triangles/"+NS+"triangle")
            active_semantic={
                channel for channel,(_,attribute) in CHANNELS.items()
                if any(attribute in face.attrib for face in signed_faces)}
            # Shared native 3MF metadata is project-scoped; an independently
            # isolated object must carry only the semantic channels actually
            # painted on that object's own fingerprinted triangles.
            for node in list(single.findall(NS+"metadata")):
                if (node.get("name") in semantic_headers.values() and
                        node.get("name") not in {
                            semantic_headers[key] for key in active_semantic}):
                    single.remove(node)
            single_resources=ET.Element(resources.tag,resources.attrib)
            single_build=ET.Element(build.tag,build.attrib)
            single_resources.append(copy.deepcopy(resources[index]))
            single_build.append(copy.deepcopy(build[index]))
            single.remove(resources)
            single.remove(build)
            single.append(single_resources)
            single.append(single_build)
            single_resources[0].set("id","1")
            single_build[0].set("objectid","1")
            settings=ET.Element("config")
            volume=copy.deepcopy(objects[index])
            volume.set("id","1")
            settings.append(volume)
            layer_node=layer_by_id.get(str(index+1))
            candidate=io.BytesIO()
            with zipfile.ZipFile(candidate,"w",
                                 compression=zipfile.ZIP_DEFLATED,
                                 allowZip64=False) as out:
                for name,data in parts.items():
                    if name==MODEL:
                        data=ET.tostring(single,encoding="utf-8",
                                         xml_declaration=True)
                    elif name==CONFIG:
                        data=ET.tostring(settings,encoding="utf-8",
                                         xml_declaration=True)
                    elif name==LAYER_RANGES:
                        if layer_node is None:
                            continue
                        layer_one=ET.Element("objects")
                        single_layer=copy.deepcopy(layer_node)
                        single_layer.set("id","1")
                        layer_one.append(single_layer)
                        data=ET.tostring(layer_one,encoding="utf-8",xml_declaration=True)
                    out.writestr(name,data)
            one=candidate.getvalue()
            is_plain=not any(PAINT in face.attrib for face in signed_faces)
            if is_plain and active_semantic:
                raise ValueError("Semantic paint on uncoloured mixed source requires a separate native contract.")
            if is_plain:
                # Never infer the material of a plain neighbour from paint
                # or RGB. Read and verify its explicit native extruder index,
                # then strip the selection before independently validating
                # its original unpainted mesh and native config.
                from .prusa_3mf_validation import validate_prusa_native_3mf
                bare=SafeET.fromstring(ET.tostring(single))
                for metadata in list(bare.findall(NS+"metadata")):
                    if metadata.get("name")=="slic3rpe:MmPaintingVersion":
                        bare.remove(metadata)
                bare_config=SafeET.fromstring(ET.tostring(settings))
                printable=bare_config.find("./object/volume")
                plain_volumes=bare_config.find("object").findall("volume")
                if (printable is None or len(plain_volumes) not in (1,2,3)
                        or (len(plain_volumes)>1 and tower is not None)):
                    raise ValueError("Plain mixed Prusa volumes need a qualified independent head.")
                extruders=[entry for entry in printable.findall("metadata")
                           if entry.get("key")=="extruder"]
                from .prusa_material_validation import _qualified_topology
                count,changer=_qualified_topology(printer_ini)
                if (len(extruders)!=1 or
                        any(meta.attrib!={"type":"volume","key":"extruder",
                                          "value":meta.get("value")}
                            for meta in extruders)):
                    raise ValueError("Plain mixed Prusa source has no exact native tool binding.")
                selected_text=extruders[0].get("value")
                if (not selected_text or not selected_text.isascii() or
                        not selected_text.isdecimal()):
                    raise ValueError("Plain mixed Prusa tool index is malformed.")
                native_tool=int(selected_text)
                if not 1<=native_tool<=count or (changer and native_tool!=1):
                    raise ValueError("Only XL/INDX plain neighbours may use non-T0 native tools.")
                printable.remove(extruders[0])
                standalone=io.BytesIO()
                with zipfile.ZipFile(standalone,"w",
                        compression=zipfile.ZIP_DEFLATED,allowZip64=False) as isolated:
                    for name,payload in parts.items():
                        if name==TOWER:
                            continue
                        if name==MODEL:
                            payload=ET.tostring(bare,encoding="utf-8",xml_declaration=True)
                        elif name==CONFIG:
                            payload=ET.tostring(bare_config,encoding="utf-8",xml_declaration=True)
                        elif name==LAYER_RANGES:
                            if layer_node is None:
                                continue
                            # Reduce the same signed owner/ID-specific native
                            # interval to the isolated plain model; the strict
                            # validator authenticates the actual range data.
                            layer_one=ET.Element("objects")
                            single_layer=copy.deepcopy(layer_node)
                            single_layer.set("id","1")
                            layer_one.append(single_layer)
                            payload=ET.tostring(layer_one,encoding="utf-8",
                                                xml_declaration=True)
                        isolated.writestr(name,payload)
                bare_project=standalone.getvalue()
                proof=validate_prusa_native_3mf(bare_project)
                if (proof["objects"]!=1 or proof["paint_channels"] or
                        (len(plain_volumes)>1 and proof["regions"]!=len(plain_volumes)-1)):
                    raise ValueError("Plain mixed Prusa source lost its typed volume.")
                # Reuse the existing native positive-E volume verifier on
                # the actual source geometry after slicing. Never infer
                # subtraction from the mere 3MF NegativeVolume annotation.
                if len(plain_volumes)>1:
                    from .modifier_gcode_audit import modifier_bounds
                    bounds,kinds=modifier_bounds(
                        bare_project,"prusaslicer",include_kinds=True)
                    if (len(bounds)!=len(plain_volumes)-1 or
                            kinds not in (
                                ["modifier_part"], ["negative_part"],
                                ["modifier_part","negative_part"])):
                        raise ValueError("Plain native regional source is unsupported.")
                    if len(bounds)==2 and all(
                            min(a[1],b[1])-max(a[0],b[0])>0.01
                            for a,b in zip(bounds[0],bounds[1])):
                        raise ValueError(
                            "Prusa plain density and cavity volumes overlap; "
                            "the signed mixed-plate compound must be disjoint.")
                vertices=resources[index].findall(
                    "./"+NS+"mesh/"+NS+"vertices/"+NS+"vertex")
                points=[tuple(float(node.get(axis)) for axis in ("x","y","z"))
                        for node in vertices]
                bounds=tuple((min(p[axis] for p in points)-2,
                              max(p[axis] for p in points)+2)
                             for axis in range(2))
                layer_bands=[]
                if layer_node is not None:
                    for band in layer_node:
                        if (band.tag!="range" or len(band)!=1 or
                                band[0].tag!="option" or
                                band[0].get("opt_key")!="layer_height"):
                            raise ValueError("Invalid independently selected plain layer band.")
                        lo,hi,target=(float(band.get("min_z")),
                                      float(band.get("max_z")),
                                      float(band[0].text))
                        if (not all(math.isfinite(x) for x in (lo,hi,target)) or
                                not 0<=lo<hi<=1000 or not .05<=target<=.5):
                            raise ValueError("Invalid plain native layer range.")
                        layer_bands.append((lo,hi,target))
                receipt.append({"tool":native_tool-1,"plain_model":True,
                                "bounds":bounds,"layer_bands":layer_bands,
                                **({"volume_project":bare_project}
                                   if len(plain_volumes)>1 else {})})
                continue
            child_volumes=objects[index].findall("./volume")
            compound=len(child_volumes)==3
            if compound:
                from .prusa_colour_compound import qualified_prusa_colour_compound
                if not qualified_prusa_colour_compound(one):
                    raise ValueError("Unqualified painted density/cavity volume pair.")
            if active_semantic and (tower is None or compound or layer_node is not None):
                raise ValueError("Mixed semantic ModelParts require a native MMU without compound regions.")
            from .prusa_colour_support import qualified_prusa_colour_support
            from .prusa_colour_seam import qualified_prusa_colour_seam
            from .prusa_colour_fuzzy import qualified_prusa_colour_fuzzy
            semantic_checks={
                "support":bool(qualified_prusa_colour_support(one)),
                "seam":bool(qualified_prusa_colour_seam(one)),
                "fuzzy":bool(qualified_prusa_colour_fuzzy(one))}
            if {key for key,value in semantic_checks.items() if value}!=active_semantic:
                raise ValueError("One or more signed native semantic channels were lost.")
            verified=validate_prusa_material_candidate(
                one,printer_ini=printer_ini,colour=True,tower=tower,
                independent_colour=tower is None,
                compound_colour=compound,
                painted_layers=layer_node is not None,
                support_colour=semantic_checks["support"],
                seam_colour=semantic_checks["seam"],
                fuzzy_colour=semantic_checks["fuzzy"])
            if active_semantic:
                semantic_projects[index]=(one,tuple(sorted(active_semantic)))
            if (verified["objects"]!=1 or len(verified["tools"])<2 or
                    verified["tools"][0]!=1):
                raise ValueError("Unsigned native Prusa painted tool assignment.")
            model_tools=tuple(t-1 for t in verified["tools"][1:])
            tool=model_tools[0]
            volume_project=one if len(child_volumes)>1 else None
            layer_bands=[]
            if layer_node is not None:
                for band in layer_node:
                    if (band.tag!="range" or len(band)!=1 or
                            band[0].tag!="option" or
                            band[0].get("opt_key")!="layer_height"):
                        raise ValueError("Malformed native painted layer range.")
                    layer_bands.append((
                        float(band.get("min_z")),float(band.get("max_z")),
                        float(band[0].text)))
            points=[tuple(float(v.get(k)) for k in ("x","y","z"))
                    for v in resources[index].findall("./"+NS+"mesh/"+NS+"vertices/"+NS+"vertex")]
            bounds=tuple((min(p[i] for p in points)-2,max(p[i] for p in points)+2)
                         for i in range(2))
            if len(model_tools)>1:
                # Native validation already authenticates a standalone typed
                # modifier/cavity on this parent. Keep the exact same
                # regional positive-E audit used by one-swatch ModelParts.
                if len(child_volumes)>2:
                    raise ValueError("Multi-swatch compound volumes lack native proof.")
                from .prusa_multi_surface import inspect_multi_surface
                # A native typed modifier adds triangles to the same 3MF
                # resource, but those faces are not printable parent colour
                # geometry. Only index the independently authenticated
                # ModelPart's own firstid/lastid face interval.
                model_end=int(child_volumes[0].get("lastid","-1"))
                if (child_volumes[0].get("firstid")!="0" or
                        not 0<=model_end<len(signed_faces)):
                    raise ValueError("Unqualified painted ModelPart face range.")
                receipt.append({"tool":tool,"tools":model_tools,
                                "multi_surface":inspect_multi_surface(
                                    signed_faces[:model_end+1],points,model_tools),
                                "bounds":bounds,"layer_bands":layer_bands,
                                **({"volume_project":volume_project}
                                   if volume_project is not None else {})})
                continue
            try:
                front,back=_wall_regions(one,tool)
            except WorkerError:
                from .prusa_partial_surface import inspect_prusa_partial_wall
                try:
                    mask=inspect_prusa_partial_wall(one,tool)
                except WorkerError:
                    from .prusa_curved_surface import inspect_prusa_curved_surface
                    try:
                        surface=inspect_prusa_curved_surface(one,tool)
                    except WorkerError:
                        from .prusa_material_validation import _qualified_topology
                        count,changer=_qualified_topology(printer_ini)
                        if changer or not 1<=tool<count:
                            raise WorkerError("Native angled multi-model paint requires an assigned independent head.")
                        from .prusa_slanted_surface import (
                            inspect_prusa_slanted_surface,_surface_tree)
                        try:
                            slanted=inspect_prusa_slanted_surface(one,tool)
                        except WorkerError:
                            # A rotated vertical split wall is not an axis-X/Y
                            # rectangle or a Z-slanted plane. Reuse the signed
                            # finite-triangle 3-D auditor with the assigned native head.
                            surface=inspect_prusa_curved_surface(
                                one,tool,allow_planar=True)
                            receipt.append({"tool":tool,"planar_xy":surface,
                                            "bounds":bounds,"layer_bands":layer_bands,
                                            **({"volume_project":volume_project}
                                               if volume_project is not None else {})})
                        else:
                            receipt.append({"tool":tool,"slanted":slanted,
                                            "slanted_index":_surface_tree(
                                                slanted["painted"],slanted["unpainted"]),
                                            "bounds":bounds,"layer_bands":layer_bands,
                                            **({"volume_project":volume_project}
                                               if volume_project is not None else {})})
                    else:
                        receipt.append({"tool":tool,"curved":surface,"bounds":bounds,
                                    "layer_bands":layer_bands,
                                    **({"volume_project":volume_project}
                                       if volume_project is not None else {})})
                else:
                    receipt.append({"tool":tool,"mask":mask,"bounds":bounds,
                                "layer_bands":layer_bands,
                                    **({"volume_project":volume_project}
                                       if volume_project is not None else {})})
            else:
                if any(not math.isfinite(n) for box in (front,back) for n in box):
                    raise ValueError("Invalid native Prusa painted wall footprint.")
                receipt.append({"tool":tool,"painted":front,"unpainted":back,
                                "bounds":bounds,"layer_bands":layer_bands,
                                    **({"volume_project":volume_project}
                                       if volume_project is not None else {})})
        for index,(project_one,channels) in semantic_projects.items():
            receipt[index]["semantic_project"]=project_one
            receipt[index]["semantic_channels"]=channels
        # Neither object may overlap any face region of the other, otherwise
        # extrusion toolpaths cannot be attributed to independent sources.
        for i,left in enumerate(receipt):
            for right in receipt[i+1:]:
                if all(min(a[1],b[1])>max(a[0],b[0])
                       for a,b in zip(left["bounds"],right["bounds"])):
                    raise ValueError("Independent Prusa native model footprints overlap.")
        return tuple(receipt)
    except WorkerError:
        raise
    except (OSError,ValueError,TypeError,IndexError,KeyError,AttributeError,
            OverflowError,zipfile.BadZipFile,ET.ParseError):
        raise WorkerError("Unqualified independent Prusa signed colour project.") from None


def _deposition_model_index(sources, x, y, old_x, old_y):
    """Attribute a deposited segment to exactly one signed XY model footprint.

    X and Y are independent axes; using X for both incorrectly drops every
    off-diagonal object and defeats native variable-layer verification.
    Ambiguous overlapping or out-of-bounds segments are never attributed.
    """
    midpoint=((x+old_x)/2,(y+old_y)/2)
    matches=[index for index,source in enumerate(sources)
             if all(low<=midpoint[axis]<=high
                    for axis,(low,high) in enumerate(source["bounds"]))]
    return matches[0] if len(matches)==1 else None


def _qualified_split_wall_counts(counts, levels, index, tool, selected):
    """Require source-local colour on most layers while allowing T0 base paths.

    Prusa 2.9.7 deposits genuine T0 foundation/corner perimeters on some
    painted faces. The signed selected paint tool must dominate those base
    paths, span most of the unpainted wall's layers, and never leak onto the
    plain region. Any *other* selected swatch is forbidden on this model.
    """
    selected_paint=counts[index][tool]["painted"]
    plain_base=counts[index][0]["plain"]
    painted_layers=len(levels[index][tool]["painted"])
    plain_layers=len(levels[index][0]["plain"])
    return (
        selected_paint>=8 and plain_base>=8 and
        painted_layers>=max(3,math.ceil(.6*plain_layers)) and plain_layers>=3 and
        counts[index][0]["painted"]<=max(2,math.floor(selected_paint*.7)) and
        counts[index][tool]["plain"]<=2 and
        all(counts[index][other]["painted"]<=2 and
            counts[index][other]["plain"]<=2
            for other in selected if other!=tool)
    )


def audit_prusa_multi_colour_gcode(data, project, *, printer_ini, tower,
                                   process_ini=None):
    """Verify positive-E on each source wall, no cross-tool or plain leakage."""
    sources=inspect_prusa_multi_colour(
        project,printer_ini=printer_ini,tower=tower)
    if not isinstance(data,bytes) or not 0<len(data)<=90*1024*1024:
        raise WorkerError("Invalid Prusa independent painted G-code.")
    if tower is not None and (not isinstance(tower,(list,tuple)) or len(tower)!=5 or
            any(type(v) not in (int,float) or not math.isfinite(v)
                for v in tower)):
        raise WorkerError("Invalid Prusa independent painted wipe tower.")
    area=None
    if tower is not None:
        tx,ty=tower[:2]
        area=(tx-6,tx+65,ty-12,ty+45)
    selected=sorted({tool for source in sources
                     for tool in source.get("tools",(source["tool"],)) if tool!=0})
    active_tools=[0,*selected]
    counts=[{tool:{"painted":0,"plain":0} for tool in active_tools}
            for _ in sources]
    # Plain T0 neighbours must remain plain for deposited model print
    # roles, including infill/support, not just external perimeters.
    # Plate-level skirt/brim may geometrically surround several models.
    plain_deposition=[{tool:0 for tool in active_tools} for _ in sources]
    plain_roles=[{tool:{} for tool in active_tools} for _ in sources]
    purge={tool:0 for tool in active_tools}
    model_z=[set() for _ in sources]
    multi_counts=[{t:{label:0 for label in (0,*source.get("tools",()))}
                   for t in active_tools} for source in sources]
    observed_xy={tool:[math.inf,-math.inf,math.inf,-math.inf,0] for tool in active_tools}
    if any(source["layer_bands"] for source in sources):
        if process_ini is None or tower is not None:
            raise WorkerError("Painted independent layer audit requires native process profile.")
        settings=validate_flat_prusa_preset(process_ini,kind="print")
        try:
            base_layer=float(settings["layer_height"])
        except (KeyError,ValueError,TypeError,OverflowError):
            raise WorkerError("Invalid painted native base layer height.") from None
        if not math.isfinite(base_layer) or not .05<=base_layer<=.5:
            raise WorkerError("Invalid painted native base layer height.")
    else:
        base_layer=None
    x=y=z=None
    from .prusa_partial_surface import _inside_triangle
    from .prusa_curved_surface import _near_signed_faces
    from .prusa_slanted_surface import (
        _surface_labels,_dot as _slope_dot,_sub as _slope_sub)
    layers=[{t:{"painted":set(),"plain":set()} for t in active_tools} for _ in sources]
    e=0.
    role=""
    active=None
    relative_e=relative_xy=False
    for line_number,raw in enumerate(io.BytesIO(data)):
        if line_number>=2_000_000 or len(raw)>16384:
            raise WorkerError("Prusa multi-colour G-code exceeds audit budget.")
        try:
            line=raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise WorkerError("Prusa multi-colour G-code must be UTF-8.") from None
        if line.startswith(";TYPE:"):
            role=line.partition(":")[2].strip().lower()
        command=line.split(";",1)[0].strip()
        if not command:continue
        op=command.split(None,1)[0].upper()
        if op.startswith("T") and op[1:].isdigit():
            active=int(op[1:])
            if active not in purge:
                raise WorkerError("Unqualified native Prusa multi-colour tool.")
            continue
        if op not in ("M82","M83","G90","G91","G92",
                      "G0","G00","G1","G01"):
            continue
        words={k.upper():float(v) for k,v in WORD.findall(command)}
        if any(not math.isfinite(v) or abs(v)>1e9 for v in words.values()):
            raise WorkerError("Nonfinite native Prusa painted G-code coordinate.")
        if op=="M82":relative_e=False
        elif op=="M83":relative_e=True
        elif op=="G90":relative_xy=False
        elif op=="G91":relative_xy=True
        elif op=="G92":
            e=words.get("E",e)
            x=words.get("X",x)
            y=words.get("Y",y)
            z=words.get("Z",z)
        else:
            old_x,old_y,old_z=x,y,z
            if relative_xy:
                x=x+words["X"] if x is not None and "X" in words else x
                y=y+words["Y"] if y is not None and "Y" in words else y
                z=z+words["Z"] if z is not None and "Z" in words else z
            else:
                x=words.get("X",x)
                y=words.get("Y",y)
                z=words.get("Z",z)
            if "E" not in words:
                continue
            delta=words["E"] if relative_e else words["E"]-e
            e=e+words["E"] if relative_e else words["E"]
            if op not in ("G1","G01") or delta<=1e-6 or active not in purge:
                continue
            if None in (x,y,old_x,old_y):
                continue
            moving=abs(x-old_x)+abs(y-old_y)>1e-7
            if moving and role!="wipe tower":
                observation=observed_xy[active]
                observation[0]=min(observation[0],(x+old_x)/2)
                observation[1]=max(observation[1],(x+old_x)/2)
                observation[2]=min(observation[2],(y+old_y)/2)
                observation[3]=max(observation[3],(y+old_y)/2)
                observation[4]+=1
            if moving and role=="wipe tower" and area is None:
                raise WorkerError("Independent Prusa heads emitted unexpected wipe tower deposition.")
            if (area is not None and moving and role=="wipe tower" and
                    area[0]<=x<=area[1] and area[2]<=y<=area[3] and
                    area[0]<=old_x<=area[1] and area[2]<=old_y<=area[3]):
                purge[active]+=1
            if moving and role not in ("wipe tower","skirt","brim","skirt/brim"):
                owner=_deposition_model_index(sources,x,y,old_x,old_y)
                if owner is not None:
                    if sources[owner].get("plain_model"):
                        plain_deposition[owner][active]+=1
                        by_role=plain_roles[owner][active]
                        by_role[role]=by_role.get(role,0)+1
                    if z is not None and old_z is not None:
                        model_z[owner].add(round(z,4))
            if not moving:
                continue
            if role in ("external perimeter","top solid infill") and None not in (z,old_z):
                from .prusa_multi_surface import classify_multi_surface
                midpoint=((x+old_x)/2,(y+old_y)/2,(z+old_z)/2)
                for index,source in enumerate(sources):
                    if ("multi_surface" not in source or
                            (role=="top solid infill" and
                             not source["multi_surface"]["top_tools"]) or
                            not all(lo<=midpoint[axis]<=hi for axis,(lo,hi)
                                    in enumerate(source["bounds"]))):
                        continue
                    label=classify_multi_surface(source["multi_surface"],midpoint)
                    if label is not None:
                        multi_counts[index][active][label]+=1
            if role!="external perimeter":
                continue
            for index,source in enumerate(sources):
                if source.get("plain_model"):
                    midpoint=((x+old_x)/2,(y+old_y)/2)
                    if all(low<=midpoint[axis]<=high
                           for axis,(low,high) in enumerate(source["bounds"])):
                        counts[index][active]["plain"]+=1
                    continue
                if "multi_surface" in source:
                    continue
                if "slanted" in source:
                    if z is None or old_z is None:
                        continue
                    midpoint=((x+old_x)/2,(y+old_y)/2,(z+old_z)/2)
                    if not all(source["bounds"][axis][0]<=midpoint[axis]<=
                               source["bounds"][axis][1] for axis in range(2)):
                        continue
                    plane=source["slanted"]
                    vector=_slope_sub(midpoint,plane["origin"])
                    if abs(_slope_dot(vector,plane["normal"]))>.95:
                        continue
                    coords=(_slope_dot(vector,plane["u"]),
                            _slope_dot(vector,plane["v"]))
                    hits=_surface_labels(source["slanted_index"],coords)
                    if len(hits)==1:
                        label=next(iter(hits))
                        counts[index][active]["plain" if label=="unpainted" else "painted"]+=1
                    continue
                if "curved" in source or "planar_xy" in source:
                    if z is None or old_z is None:
                        continue
                    midpoint=((x+old_x)/2,(y+old_y)/2,(z+old_z)/2)
                    if not all(source["bounds"][axis][0]<=midpoint[axis]<=
                               source["bounds"][axis][1] for axis in range(2)):
                        continue
                    plain,painted=_near_signed_faces(
                        (source["curved"] if "curved" in source else
                         source["planar_xy"])["spatial_index"],midpoint)
                    if min(plain,painted)>.85 or abs(plain-painted)<.17:
                        continue
                    kind="painted" if painted<plain else "plain"
                    counts[index][active][kind]+=1
                    if "planar_xy" in source:
                        layers[index][active][kind].add(round(z,3))
                    continue
                if "mask" in source:
                    mask=source["mask"]
                    if z is None or old_z is None or abs(z-old_z)>.001:
                        continue
                    before=(old_x,old_y);after=(x,y)
                    axis=mask["axis"];tangent=1-axis
                    if (abs(before[axis]-mask["plane"])>1.5 or
                        abs(after[axis]-mask["plane"])>1.5 or
                        abs(before[tangent]-after[tangent])<1e-5):
                        continue
                    point=((before[tangent]+after[tangent])/2,z)
                    hits=[kind for kind in ("painted","unpainted") if any(
                        _inside_triangle(point,tri) for tri in mask[kind])]
                    if len(hits)==1:
                        kind="plain" if hits[0]=="unpainted" else "painted"
                        counts[index][active][kind]+=1
                        layers[index][active][kind].add(round(z,3))
                    continue
                for kind,region in (("painted",source["painted"]),
                                    ("plain",source["unpainted"])):
                    if (region[0]<=x<=region[1] and
                            region[2]<=y<=region[3] and
                            region[0]<=old_x<=region[1] and
                            region[2]<=old_y<=region[3]):
                        counts[index][active][kind]+=1
    for i,source in enumerate(sources):
        tool=source["tool"]
        if source.get("plain_model"):
            if (counts[i][tool]["plain"]<20 or
                    plain_deposition[i][tool]<20 or
                    any(plain_deposition[i][other]>2
                        for other in active_tools if other!=tool)):
                raise WorkerError(
                    "Native Prusa mixed plain object lost its assigned extrusion "
                    "or received deposition from an unselected tool: " +
                    repr({"model":i+1,"all_roles":plain_roles[i],
                          "model_moves":plain_deposition[i],
                          "exterior_moves":counts[i]}))
            continue
        if "multi_surface" in source:
            from .prusa_multi_surface import audit_multi_surface_counts
            audit_multi_surface_counts(multi_counts[i],source["tools"])
            continue
        if "slanted" in source:
            if (counts[i][tool]["painted"]<8 or counts[i][0]["plain"]<8 or
                    counts[i][tool]["plain"]>max(2,counts[i][tool]["painted"]//25) or
                    counts[i][0]["painted"]>max(2,counts[i][tool]["painted"]//8) or
                    any(counts[i][other]["painted"]>2 or
                        counts[i][other]["plain"]>2 for other in selected if other!=tool)):
                raise WorkerError("Native Prusa multi-model slanted deposition mismatched signed planar facets.")
            continue
        if "curved" in source or "planar_xy" in source:
            planar="planar_xy" in source
            base_painted_limit=(counts[i][tool]["painted"] if planar
                                else counts[i][tool]["painted"]//6)
            if (planar and (
                    len(layers[i][0]["plain"])<3 or
                    len(layers[i][tool]["painted"])<max(
                        3,math.ceil(.6*len(layers[i][0]["plain"]))))):
                raise WorkerError(
                    "Rotated multi-model Prusa paint did not retain material across layers.")
            if (counts[i][tool]["painted"]<20 or counts[i][0]["plain"]<35 or
                    counts[i][0]["painted"]>max(10,base_painted_limit) or
                    counts[i][tool]["plain"]>max(3,counts[i][tool]["painted"]//20) or
                    any(counts[i][other]["painted"]>2 for other in selected if other!=tool) or
                    any(counts[i][other]["plain"]>2 for other in selected if other!=tool)):
                raise WorkerError("Native Prusa multi-model curved deposition mismatched signed 3D facets: "+repr({"model":i+1,"tool":tool,"counts":counts[i]}))
            continue
        if "mask" in source:
            if not _qualified_split_wall_counts(counts,layers,i,tool,selected):
                raise WorkerError(
                    "Native Prusa multi-model split-wall deposition mismatched signed facets: "+
                    repr({"model":i+1,"tool":tool,"counts":counts[i],
                          "painted_layers":len(layers[i][tool]["painted"]),
                          "plain_layers":len(layers[i][0]["plain"])}))
            continue
        if (counts[i][tool]["painted"]<20 or
                counts[i][0]["plain"]<20 or
                # Prusa 2.9.7 legitimately uses T0 for base/foundation
                # perimeters on the *painted* face (200 T0 vs 300 Tn in
                # genuine MMU two-model output). It must never deposit a
                # different *painted* tool in that independently signed wall.
                any(counts[i][other]["painted"]>2
                    for other in selected if other!=tool) or
                any(counts[i][other]["plain"]>2
                    for other in selected)):
            raise WorkerError(
                "Native Prusa multi-colour G-code changed independent wall material.")
    if tower is not None and any(purge[t]<10 for t in active_tools):
        raise WorkerError("Native Prusa multi-model colour omitted required moving wipe purging: "+repr({"selected":active_tools,"deposited":purge}))
    for source in sources:
        if "semantic_project" in source:
            signed=source["semantic_project"]
            for channel in source["semantic_channels"]:
                if channel=="support":
                    from .prusa_colour_support import audit_prusa_colour_support_gcode
                    audit_prusa_colour_support_gcode(
                        data,signed,model_local=True,allowed_tools=active_tools)
                elif channel=="fuzzy":
                    from .prusa_colour_fuzzy import audit_prusa_colour_fuzzy_gcode
                    audit_prusa_colour_fuzzy_gcode(data,signed,model_local=True)
                elif channel=="seam":
                    from .prusa_colour_seam import audit_prusa_colour_seam_gcode
                    audit_prusa_colour_seam_gcode(data,signed,model_local=True)
        if "volume_project" in source:
            if source.get("plain_model"):
                from .modifier_gcode_audit import audit_modifier_positive_e
                audit_modifier_positive_e(
                    data,source["volume_project"],"prusaslicer")
            else:
                from .prusa_colour_compound import audit_prusa_painted_volume_effects
                audit_prusa_painted_volume_effects(data,source["volume_project"])
    if base_layer is not None:
        for index,source in enumerate(sources):
            zs=sorted(model_z[index])
            for lo,hi,target in source["layer_bands"]:
                steps=[b-a for a,b in zip(zs,zs[1:])
                       if a>=lo+target and b<=hi-target]
                matched=sum(abs(step-target)<=max(.018,target*.12) for step in steps)
                if len(steps)<4 or matched<math.ceil(.65*len(steps)):
                    raise WorkerError("Native Prusa painted object ignored variable layer ranges: "+repr({"model":index+1,"expected":target,"sampled":len(steps),"matched":matched,"delta_sample":steps[:12],"z_count":len(zs),"z_first":zs[:5],"z_last":zs[-5:],"source_bounds":source["bounds"],"observed_xy_by_tool":observed_xy,"model_colour_counts":counts[index]}))
    return {"per_model_wall_moves":counts,
            "per_model_multi_surface_moves":multi_counts,
            "tower_extrusion_moves":purge,
            "offline_only":True}


def audit_prusa_multi_colour_worker_output(data, files):
    """Use the exact authenticated process profile for worker-side layer audit.

    The owner repeats the identical signed project/process audit before storing
    the result. Neither side may infer layer-height compliance from 3MF alone.
    """
    details=files["prusa_offline_multi_colour"]
    return audit_prusa_multi_colour_gcode(
        data,files["model"],printer_ini=files["printer_profile"],
        tower=details["tower"],process_ini=files["process_profile"])
