import bpy
import datetime
import numpy as np #type: ignore
import re
import mathutils
from .. import CGMP_Library as cgmp
from bpy.app.handlers import persistent


# SECTION functions & constants ###############################################################
###############################################################################################

CGMP_VAULT_SCENE = "CGMP_VAULT"
CGMP_GNODE_MODIFIER = "GNodeProxy"
CGMP_MATERIAL_OVERRIDE_MODIFIER = "MATERIAL_OVERRIDE"
CGMP_VIRTUAL_UVS_MODIFIER = "VIRTUAL_UVS"
CGMP_GNODE_GROUP = "GNODE"
PROXY_ID_ATTR = "CGMP_PROXY_ID_"
ASSET_ID_ATTR = "CGMP_ASSET_ID_"

# @persistent
# def load_handler(dummy):
#     return
#     bpy.ops.object.cgmp_monitor_deployed_color('INVOKE_DEFAULT')
#     pass

@persistent
def depsgraph_pre_handler(scene: bpy.types.Scene, depsgraph):
    # return
    update_on_scene_change(scene)
    update_proxy_validity()
    verify_cgmp_modifier_uniqueness(scene)
    update_masking_attributes(scene)
    check_asset_id_attr()
    check_proxy_id_attr()
    update_deleted_mode_collections(scene)
    update_material_overrides(scene)
    update_virtual_uvs_slots(scene) #TODO check function
    update_child_constraints(scene) # NOTE watch out. as soon as coll parent coll loses deployed state, constraints get applied!
    [update_shadow_collection(coll) for coll in bpy.data.collections if coll.CGMP_Collection_Manager.Is_Asset_Collection and coll.CGMP_Collection_Manager.Is_Deployed]
    update_cgmp_colors(scene)


# helper functions
def get_names_from_string(string_property):
    if len(string_property) == 0:
        return None
    name_list = re.split(r'\s*,\s*', string_property)
    return name_list

def set_active_collection(collection, context):
    layer_collections = context.view_layer.layer_collection
    collection_path = collection.name
    
    def recurse(layer_colls, coll_name):
        for coll in layer_colls.children:
            if coll.collection.name == coll_name:
                context.view_layer.active_layer_collection = coll
                return True
            if recurse(coll, coll_name):
                return True
        return False
    
    recurse(layer_collections, collection_path)

def create_geometry_node(node_group, type, name, label, location):
    node = node_group.nodes.new(type)
    node.name = name
    node.label = label
    node.location = location
    return node


# proxy and assets
def get_deployed_parent_coll(active_object: bpy.types.Object, scene) -> bpy.types.Collection:
    def recursive(coll, last_deployed_coll):
        if coll.CGMP_Collection_Manager.Is_Deployed:
            last_deployed_coll = coll

        for obj in coll.objects:
            if obj == active_object and coll.CGMP_Collection_Manager.Is_Deployed:
                return coll
            elif obj == active_object:
                return last_deployed_coll

        for child_coll in coll.children:
            result = recursive(child_coll, last_deployed_coll)
            if result:
                return result

    return recursive(scene.collection, None)

def get_asset_coll_from_child(collection):
    list = []
    for asset_coll in (asset_coll for asset_coll in bpy.data.collections if asset_coll.CGMP_Collection_Manager.Is_Asset_Collection):
        if collection in asset_coll.children_recursive:
            list.append(asset_coll)
    if len(list) == 0:
        return None
    if len(list) == 1:
        return list[0]
    for asset_coll in list:
        for child in asset_coll.children_recursive:
            if child in list:
                break
        else:
            return asset_coll

def get_mesh_assets_from_proxy(proxy: bpy.types.Object) -> list:
    def proxy_objects(proxy: bpy.types.Object, obj_set: set, proxy_list: list):
        asset_coll = proxy.CGMP_Asset_Manager.Asset_Collection
        for obj in asset_coll.all_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is False:
                if obj.type == "MESH":
                    obj_set.add(obj)
            else:
                for proxy in proxy_list:
                    if proxy == obj:
                        # cgmp.message("loop in proxy detected", "Get Proxy Assets", "ERROR") #TODO fix this since two diff proxies having same sub proxy are included as well
                        # break
                        pass
                else:
                    proxy_list.append(obj)
                    proxy_objects(obj, obj_set, proxy_list)
    obj_set = set()
    proxy_list = []        
    proxy_objects(proxy, obj_set, proxy_list)
    obj_set = list(obj_set)
    return obj_set

def get_sub_proxies_recursive_from_proxy(proxy: bpy.types.Object) -> list:
    sub_proxies = set()
    def recursive_sub_proxy(sub_proxies : set, child_proxy: bpy.types.Object):
        for obj in child_proxy.CGMP_Asset_Manager.Asset_Collection.all_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is True:
                sub_proxies.add(obj)
                recursive_sub_proxy(sub_proxies, obj)
    recursive_sub_proxy(sub_proxies, proxy)
    return list(sub_proxies)

def get_asset_coll_from_obj(obj):
    scene = bpy.data.scenes[CGMP_VAULT_SCENE]
    asset_colls = [coll for coll in scene.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Asset_Collection is True]
    for coll in asset_colls:
        child_objs = coll.all_objects
        if obj.name in child_objs:
            return coll
    return None

def get_top_level_deployed_asset_coll(obj, scene = None):
    if scene:
        dep_colls = [coll for coll in scene.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Deployed]
    else:
        dep_colls = [coll for coll in bpy.data.collections if coll.CGMP_Collection_Manager.Is_Deployed]
    if len(dep_colls) == 0:
        return None
    for coll in dep_colls:
        if obj.name in coll.all_objects:
            current = dep_colls.pop()
            break
    else:
        return None
    while True:
        for coll in reversed(dep_colls):
            if current not in coll.children_recursive:
                dep_colls.remove(coll)
        if len(dep_colls) == 0:
            return current
        current = dep_colls.pop()     

def get_deployed_colls_in_collection(collection, deployed_list = None):
    def recursive(coll, deployed_list):
        for child_coll in coll.children:
            if child_coll.CGMP_Collection_Manager.Is_Deployed is True:
                deployed_list.append(child_coll)
            else:
                recursive(child_coll, deployed_list)
    if not deployed_list:
        deployed_list = list()
    recursive(collection, deployed_list)
    return deployed_list

def get_maskable_collections(coll_set):
    new_colls = set()
    for coll in coll_set:
        for obj in coll.all_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy:
                new_colls.add(obj.CGMP_Asset_Manager.Asset_Collection)
    update_colls = new_colls - coll_set
    if len(update_colls) != 0:
        coll_set |= new_colls
        get_maskable_collections(coll_set)

def add_child_constraint(child_obj, parent_obj, clear_inverse = True):
    constraint = child_obj.constraints.new("CHILD_OF")
    constraint.name = "CGMP_CHILD_OF"
    constraint.target = parent_obj
    if clear_inverse:
        constraint.inverse_matrix = mathutils.Matrix.Identity(4)
    return constraint
    
def update_proxy_modifiers(context):
    for obj in bpy.data.objects:
        if obj.CGMP_Asset_Manager.Is_Proxy:
            gnode_mod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
            if gnode_mod:
                gnode_mod.node_group.interface_update(context)

def verify_cgmp_modifier_uniqueness(scene):
    for obj in scene.objects:
        if obj.CGMP_Asset_Manager.Is_Proxy is True and obj.select_get() == True:
            mat_override_mod = obj.modifiers.get(CGMP_MATERIAL_OVERRIDE_MODIFIER)
            virtual_uv_mod = obj.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
            if mat_override_mod:
                if mat_override_mod.node_group.users != 1:
                    new_node_group = mat_override_mod.node_group.copy()
                    mat_override_mod.node_group = new_node_group
            if virtual_uv_mod:
                if virtual_uv_mod.node_group.users != 1:
                    new_node_group = virtual_uv_mod.node_group.copy()
                    virtual_uv_mod.node_group = new_node_group

def sort_modifier_stack(proxy):
    proxy_mod_index = proxy.modifiers.find(CGMP_GNODE_MODIFIER)
    mat_override_index = proxy.modifiers.find(CGMP_MATERIAL_OVERRIDE_MODIFIER)
    if proxy_mod_index != -1 and mat_override_index != -1:
        if proxy_mod_index > mat_override_index:
            proxy.modifiers.move(proxy_mod_index, mat_override_index)
    mat_override_index = proxy.modifiers.find(CGMP_MATERIAL_OVERRIDE_MODIFIER)
    virtual_uv_index = proxy.modifiers.find(CGMP_VIRTUAL_UVS_MODIFIER)
    if virtual_uv_index != -1 and mat_override_index != -1:
        if mat_override_index > virtual_uv_index:
            proxy.modifiers.move(mat_override_index, virtual_uv_index)

def update_child_constraints(scene):
    for obj in scene.collection.all_objects:
        dep_coll = get_deployed_parent_coll(obj,scene)
        if not dep_coll:
            constraint = obj.constraints.get("CGMP_CHILD_OF")
            if constraint:
                mat = obj.matrix_world.copy()
                obj.constraints.remove(constraint)
                obj.matrix_world = mat
        if dep_coll:
            if dep_coll.CGMP_Collection_Manager.Master_Asset_Coll:
                proxy = dep_coll.CGMP_Collection_Manager.Master_Asset_Coll.CGMP_Collection_Manager.Deployed_Proxy
            else:
                proxy = dep_coll.CGMP_Collection_Manager.Deployed_Proxy
            constraint = obj.constraints.get("CGMP_CHILD_OF")
            if not constraint:
                obj.matrix_world = proxy.matrix_world.inverted() @ obj.matrix_world
                add_child_constraint(obj, proxy)
            else:
                if constraint.target != proxy:
                    mat = obj.matrix_world.copy()
                    constraint.target = None
                    obj.matrix_world = proxy.matrix_world.inverted() @ mat
                    constraint.target = proxy

def update_shadow_collection(asset_coll):
    shadow_coll = asset_coll.CGMP_Collection_Manager.Shadow_Collection
    # update the collection structure in shadow coll
    def recursive(source_coll, ref_coll):
        ## check objects in current collection hierarchy
        src_objs = set(obj for obj in source_coll.objects)
        ref_objs = set(obj for obj in ref_coll.objects)
        add_objects = src_objs - ref_objs
        remove_objects = ref_objs - src_objs
        for obj in remove_objects:
            ref_coll.objects.unlink(obj)
        for obj in add_objects:
            ref_coll.objects.link(obj)
        ## handle child_colls in current collection hierarchy
        src_coll_names = set(f"SHADOW_{coll.name}" for coll in source_coll.children if coll.CGMP_Collection_Manager.Is_Deployed is False or coll.CGMP_Collection_Manager.Master_Asset_Coll == asset_coll)
        ref_coll_names = set(coll.name for coll in ref_coll.children)
        add_coll_names = set(src_coll_names - ref_coll_names)
        remove_coll_names = set(ref_coll_names - src_coll_names)
        # print("src_colls:  ",src_coll_names)
        # print("ref_colls):   " , ref_coll_names)
        # print("add_colls:    ",add_coll_names)
        # print("remove_colls:    ",remove_coll_names)
        for coll_name in remove_coll_names:
            coll = bpy.data.collections.get(coll_name)
            child_colls = coll.children_recursive # first delete any child collections of the collection to be removed
            for child_coll in reversed(child_colls):
                bpy.data.collections.remove(child_coll)
            bpy.data.collections.remove(coll)
        for coll_name in add_coll_names:
            coll_check = bpy.data.collections.get(coll_name) # jsut to be safe check if new shadow coll does already exist
            if coll_check:
                print("coll check found something")
                bpy.data.collections.remove(coll_check)
            new_child_coll = bpy.data.collections.new(coll_name)
            new_child_coll.CGMP_Collection_Manager.Is_Shadow = True
            ref_coll.children.link(new_child_coll)
        ### add the proxies which are currently deployed assets inside current also dep asset coll
        proxies = [coll.CGMP_Collection_Manager.Deployed_Proxy if not coll.CGMP_Collection_Manager.Master_Asset_Coll 
                   else coll.CGMP_Collection_Manager.Master_Asset_Coll.CGMP_Collection_Manager.Deployed_Proxy 
                   for coll in source_coll.children if coll.CGMP_Collection_Manager.Is_Deployed is True and coll.CGMP_Collection_Manager.Master_Asset_Coll != asset_coll]
        for proxy in proxies: 
            ref_coll.objects.link(proxy)
        for src_child_coll in (coll for coll in source_coll.children if coll.CGMP_Collection_Manager.Is_Deployed is False or coll.CGMP_Collection_Manager.Master_Asset_Coll == asset_coll):
            ref_child_coll = ref_coll.children.get(f"SHADOW_{src_child_coll.name}")
            if ref_child_coll is None: #TODO remove
                print("tried to get", f"SHADOW_{src_child_coll.name}")
            else:
                recursive(src_child_coll,ref_child_coll)
    recursive(asset_coll, shadow_coll)

def update_proxy_slots(asset_coll):
    update_shadow_collection(asset_coll)
    shadow_asset_coll = asset_coll.CGMP_Collection_Manager.Shadow_Collection # use shadow coll since no filtering of sub dep asset colls necessary
    asset_child_colls_names = set(coll.name for coll in shadow_asset_coll.children_recursive)
    asset_child_colls_names.add(shadow_asset_coll.name)
    proxy_slots_mode_colls_names = set(item.name for item in asset_coll.CGMP_Collection_Manager_Proxy_Slots)
    remove_slots_names = proxy_slots_mode_colls_names - asset_child_colls_names
    add_slots_names = asset_child_colls_names - proxy_slots_mode_colls_names

    for name in remove_slots_names:
        item =  asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(name)
        index =  asset_coll.CGMP_Collection_Manager_Proxy_Slots.find(name)
        bpy.data.objects.remove(item.Deployed_Proxy) # Shadow_Collection deletion already handled in update_shadow_collection()
        asset_coll.CGMP_Collection_Manager_Proxy_Slots.remove(index)
    dep_proxy = asset_coll.CGMP_Collection_Manager.Deployed_Proxy
    for name in add_slots_names:
        item = asset_coll.CGMP_Collection_Manager_Proxy_Slots.add()
        item.name = name
        shadow_mode_coll = bpy.data.collections.get(name)
        dep_mode_proxy = dep_proxy.copy()
        dep_mode_proxy.name = "SHADOW_" + dep_mode_proxy.name[:-4]

        dep_mode_proxy.CGMP_Asset_Manager.Is_Proxy = False # so reference proxies are ignored in proxy searches
        dep_mode_proxy.CGMP_Asset_Manager.Is_Shadow = True
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_0"] = shadow_mode_coll
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_1"] = None 
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_2"] = "" 
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_3"] = False 
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_4"] = True 
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_5"] = False 
        dep_mode_proxy.modifiers[CGMP_GNODE_MODIFIER]["Input_6"] = False 
        item.Deployed_Proxy = dep_mode_proxy
        item.Shadow_Collection = shadow_mode_coll
  
def update_proxy_validity():
    for obj in (obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Is_Proxy is True):
        if obj.CGMP_Asset_Manager.Is_Shadow is False:
            gMod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
            if not gMod:
                obj.CGMP_Asset_Manager.property_unset("Asset_Collection")
                obj.CGMP_Asset_Manager.property_unset("Is_Proxy")
                obj.CGMP_Asset_Manager.property_unset("Is_Shadow")
                obj.CGMP_Asset_Manager.property_unset("Proxy_Mode")
                obj.CGMP_Asset_Manager.property_unset("Is_Mask_Active")
                obj.CGMP_Asset_Manager.property_unset("Is_Real_Mesh")
                obj.CGMP_Asset_Manager.property_unset("Color_Tag")
                # obj.CGMP_Asset_Manager.property_unset("Observe_Material")
                obj.CGMP_Asset_Manager.property_unset("Proxy_Morph_Data")
                obj.CGMP_Asset_Manager.property_unset("Is_Morph")
                obj.CGMP_Asset_Manager.property_unset("Validate_Attr_NameID")
                obj.CGMP_Asset_Manager.property_unset("Validate_Attr_Mask")
                obj.CGMP_Asset_Manager.property_unset("UV_Map_Count")
                obj.CGMP_Asset_Manager.property_unset("Stack_Size")

                obj.CGMP_Asset_Material_Overrides.clear()
                obj.CGMP_Asset_VirtUal_UVs_Repack.clear()
                obj.CGMP_Asset_UVs.clear()

                uvmod = obj.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
                if uvmod:
                    obj.modifiers.remove(uvmod)
                matmod = obj.modifiers.get(CGMP_MATERIAL_OVERRIDE_MODIFIER)
                if matmod:
                    obj.modifiers.remove(matmod)

def check_asset_id_attr():
    asset_colls = [coll for coll in bpy.data.collections if coll.CGMP_Collection_Manager.Is_Asset_Collection]
    for obj in (obj for coll in asset_colls for obj in coll.all_objects if obj.type == "MESH"):
        attr_ident = obj.data.attributes.get(f"{ASSET_ID_ATTR}{obj.name}")
        if attr_ident:
            if len(obj.data.vertices) != obj.CGMP_Asset_Manager.Validate_Attr_NameID:
                obj.data.attributes.remove(attr_ident)
        if attr_ident is None:
            attr_ident = obj.data.attributes.new(name=f"{ASSET_ID_ATTR}{obj.name}", type='BOOLEAN', domain='POINT')
            values = np.ones(len(obj.data.vertices), dtype=np.bool)
            attr_ident.data.foreach_set("value", values)
            obj.CGMP_Asset_Manager.Validate_Attr_NameID = len(obj.data.vertices)
            for attr in reversed(obj.data.attributes):
                if attr.name.startswith(ASSET_ID_ATTR) and attr != attr_ident:
                    obj.data.attributes.remove(attr)

def check_proxy_id_attr():
    for obj in (obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Is_Proxy):
        gMod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
        if gMod:
            if gMod["Input_2"] != f"{PROXY_ID_ATTR}{obj.name}":
                gMod["Input_2"] = f"{PROXY_ID_ATTR}{obj.name}"
                            
def update_masking_attributes(scene):
    asset_colls = set()
    for obj in scene.objects:
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            continue
        gnode_mod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
        if not gnode_mod:
            continue
        if gnode_mod["Input_5"] is True:
            asset_colls.add(obj.CGMP_Asset_Manager.Asset_Collection)
    get_maskable_collections(asset_colls)
    for coll in asset_colls:
        for obj in coll.all_objects:
            if obj.type == 'MESH':
                mask = obj.data.attributes.get("CGMP_Mask")
                if obj.display_type == "WIRE" or obj.display_type == "BOUNDS":
                    if mask:
                        if len(obj.data.vertices) != obj.CGMP_Asset_Manager.Validate_Attr_Mask:
                            obj.data.attributes.remove(mask)
                    if mask is None:
                        mask = obj.data.attributes.new(name="CGMP_Mask", type='BOOLEAN', domain='POINT')
                        values = np.ones(len(obj.data.vertices), dtype=np.bool)
                        mask.data.foreach_set("value", values)
                        obj.CGMP_Asset_Manager.Validate_Attr_Mask = len(obj.data.vertices)
                else:
                    if mask is not None:
                        obj.data.attributes.remove(mask)

def update_on_scene_change(scene):
    if bpy.context.window_manager.CGMP_Manager.current_scene == scene:
        return
    bpy.context.window_manager.CGMP_Manager.current_scene = scene

    pass
                        


# color
def get_folder_colls(collection, coll_list):
    if collection.children:
        for child in collection.children:
            if not child.CGMP_Collection_Manager.Is_Asset_Collection:
                coll_list.append(child)
                get_folder_colls(child, coll_list)

def update_cgmp_colors(scene):
    collections = set(coll for coll in bpy.data.collections)
    asset_colls = set(coll for coll in collections if coll.CGMP_Collection_Manager.Is_Asset_Collection)
    base_colls = set(coll.CGMP_Collection_Manager.Base_Collection for coll in asset_colls if coll.CGMP_Collection_Manager.Base_Collection)
    high_colls = set(coll.CGMP_Collection_Manager.Highpoly_Collection for coll in asset_colls if coll.CGMP_Collection_Manager.Highpoly_Collection)
    low_colls = set(coll.CGMP_Collection_Manager.Lowpoly_Collection for coll in asset_colls if coll.CGMP_Collection_Manager.Lowpoly_Collection)
    deployed_colls = set(coll for coll in collections if coll.CGMP_Collection_Manager.Is_Deployed)
    asset_colls -= deployed_colls
    base_colls -= deployed_colls
    high_colls -= deployed_colls
    low_colls -= deployed_colls
    sub_asset_colls = set()
    for coll in asset_colls:
        for child_coll in coll.children_recursive:
            sub_asset_colls.add(child_coll)
    sub_asset_colls -= (asset_colls | deployed_colls| base_colls | high_colls | low_colls)
    folder_colls = []
    if scene.name == CGMP_VAULT_SCENE:
        folder_colls = []
        get_folder_colls(scene.collection, folder_colls)
    folder_colls = set(folder_colls)
    normal_colls = collections - (asset_colls|base_colls|high_colls|low_colls|deployed_colls|sub_asset_colls|folder_colls)
    
    # color collections
    ## asset coll
    for coll in asset_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 1:
            coll.color_tag = "COLOR_06"
            coll.CGMP_Collection_Manager.Color_Tag = 1
    ## deployed colls
    for coll in deployed_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 2:
            coll.color_tag = "COLOR_01"
            coll.CGMP_Collection_Manager.Color_Tag = 2
    ## sub asset coll
    for coll in sub_asset_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 3:
            coll.color_tag = "COLOR_07"
            coll.CGMP_Collection_Manager.Color_Tag = 3   
    for coll in base_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 7:
            coll.color_tag = "COLOR_08"
            coll.CGMP_Collection_Manager.Color_Tag = 7   
    for coll in high_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 5:
            coll.color_tag = "COLOR_04"
            coll.CGMP_Collection_Manager.Color_Tag = 5   
    for coll in low_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 6:
            coll.color_tag = "COLOR_02"
            coll.CGMP_Collection_Manager.Color_Tag = 6   
    
    ## folder
    for coll in folder_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 4:
            coll.color_tag = "COLOR_05"
            coll.CGMP_Collection_Manager.Color_Tag = 4
    # normal
    for coll in normal_colls:
        if coll.CGMP_Collection_Manager.Color_Tag != 0:
            coll.color_tag = "NONE"
            coll.CGMP_Collection_Manager.Color_Tag = 0
    
    # color objects
    objects = set(obj for obj in scene.objects if obj.type == "MESH")
    proxies = set(obj for obj in objects if obj.CGMP_Asset_Manager.Is_Proxy is True)
    morphed_proxies = set(obj for obj in proxies if obj.CGMP_Asset_Manager.Is_Morph is True)
    proxies -= morphed_proxies
    sub_proxies = set()
    for coll in deployed_colls:
        for obj in coll.all_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is True:
                sub_proxies.add(obj)
    sub_proxies &= objects
    sub_proxies -= morphed_proxies
    proxies -= sub_proxies
    deployed_assets = set()
    for coll in asset_colls | deployed_colls:
        for obj in coll.all_objects:
            if obj.type != "MESH":
                continue
            if obj.CGMP_Asset_Manager.Is_Proxy is True:
                continue
            if bpy.context.window_manager.CGMP_Manager.display_shear is True and cgmp.has_matrix_shear(obj.matrix_world) is True:
                if obj.CGMP_Asset_Manager.Color_Tag != 6:
                    obj.color = coll.CGMP_Collection_Manager.ShearColor
                    obj.CGMP_Asset_Manager.Color_Tag = 6
            elif obj.CGMP_Asset_Manager.Color_Tag != 1: # must be handled on set() creation since coll ref is needed for color
                obj.color = coll.CGMP_Collection_Manager.AssetColor
                obj.CGMP_Asset_Manager.Color_Tag = 1
            deployed_assets.add(obj)
    deployed_assets = ((deployed_assets - proxies) - sub_proxies) - morphed_proxies

    # print(asset_colls)
    # print(proxies)
    # print(morphed_proxies)
    # print(deployed_assets)
    # print(sub_proxies)
    # print(((((objects - proxies) - morphed_proxies) - sub_proxies) - deployed_assets))

    ## proxies
    for obj in proxies:
        if bpy.context.window_manager.CGMP_Manager.display_shear is True and cgmp.has_matrix_shear(obj.matrix_world) is True:
            if obj.CGMP_Asset_Manager.Color_Tag != 6:
                obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.ShearColor
                obj.CGMP_Asset_Manager.Color_Tag = 6
        elif obj.CGMP_Asset_Manager.Color_Tag != 2:
            obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.ProxyColor
            obj.CGMP_Asset_Manager.Color_Tag = 2
    ## sub proxies
    for obj in sub_proxies:
        if bpy.context.window_manager.CGMP_Manager.display_shear is True and cgmp.has_matrix_shear(obj.matrix_world) is True:
            if obj.CGMP_Asset_Manager.Color_Tag != 6:
                obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.ShearColor
                obj.CGMP_Asset_Manager.Color_Tag = 6
        elif obj.CGMP_Asset_Manager.Color_Tag != 3:
            obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.SubProxyColor
            obj.CGMP_Asset_Manager.Color_Tag = 3       
    ## morphed proxies
    for obj in morphed_proxies:
        if obj.CGMP_Asset_Manager.Is_Morph:
            if obj.CGMP_Asset_Manager.Color_Tag != 5:
                obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.MorphColor
                obj.CGMP_Asset_Manager.Color_Tag = 5
    ## normal objects
    for obj in ((((objects - proxies) - morphed_proxies) - sub_proxies) - deployed_assets):
        if obj.CGMP_Asset_Manager.Color_Tag != 0:
            obj.color = (1,1,1,1)
            obj.CGMP_Asset_Manager.Color_Tag = 0

# !SECTION ####################################################################################
# SECTION custom properties ###################################################################

def registerPropGroups():
    bpy.types.Object.CGMP_Asset_Manager = bpy.props.PointerProperty(type=CGMP_Asset_Manager)
    bpy.types.Object.CGMP_Asset_Material_Overrides = bpy.props.CollectionProperty(type=CGMP_Asset_Material_Overrides)
    bpy.types.Object.CGMP_Asset_VirtUal_UVs_Repack = bpy.props.CollectionProperty(type=CGMP_Asset_VirtUal_UVs_Repack)
    bpy.types.Object.CGMP_Asset_UVs = bpy.props.CollectionProperty(type=CGMP_Asset_UVs)
    bpy.types.Collection.CGMP_Collection_Manager = bpy.props.PointerProperty(type=CGMP_Collection_Manager)
    bpy.types.Collection.CGMP_Collection_Manager_Proxy_Slots = bpy.props.CollectionProperty(type=CGMP_Collection_Manager_Proxy_Slots)
    bpy.types.WindowManager.CGMP_Manager = bpy.props.PointerProperty(type=CGMP_Manager)
    
def unregisterPropGroups():
    del bpy.types.Object.CGMP_Asset_Manager
    del bpy.types.Object.CGMP_Asset_Material_Overrides
    del bpy.types.Object.CGMP_Asset_VirtUal_UVs_Repack
    del bpy.types.Object.CGMP_Asset_UVs
    del bpy.types.Collection.CGMP_Collection_Manager
    del bpy.types.Collection.CGMP_Collection_Manager_Proxy_Slots
    del bpy.types.WindowManager.CGMP_Manager

def proxy_collection_poll(self, collection):
    return collection.CGMP_Collection_Manager.Is_Asset_Collection

def folder_collection_poll(self, collection):
    scene_coll = bpy.data.scenes[CGMP_VAULT_SCENE].collection
    coll_list = []
    get_folder_colls(scene_coll, coll_list)
    for coll in coll_list:
        if coll == collection:
            return True
    return False

class CGMP_Manager(bpy.types.PropertyGroup):
    asset_coll : bpy.props.PointerProperty(type=bpy.types.Collection,name = "Asset Collection", poll = proxy_collection_poll)
    folder_coll : bpy.props.PointerProperty(type = bpy.types.Collection,name= "Folder Collection", poll = folder_collection_poll)
    display_shear : bpy.props.BoolProperty(default=True)
    current_scene: bpy.props.PointerProperty(type=bpy.types.Scene)

def proxy_mode_collection_poll(self, collection):
    if self.Asset_Collection is None:
        return False
    valid_colls = set(self.Asset_Collection.children_recursive)
    non_valid_colls = set()
    sub_asset_colls = [coll for coll in self.Asset_Collection.children_recursive if coll.CGMP_Collection_Manager.Is_Asset_Collection is True]
    non_valid_colls.update(sub_asset_colls)
    for coll in sub_asset_colls:
        non_valid_colls.update([child_coll for child_coll in coll.children_recursive])
    valid_colls -= non_valid_colls
    for val_coll in list(valid_colls):
        if val_coll == collection:
            return True
    return False

def is_real_mesh_update(self, context):
    build_virtual_uvs_gNode(self.id_data)

def proxy_mode_collection_update(self, context):
    proxy = self.id_data
    proxy_mode_coll = self.Proxy_Mode
    geo_mod = proxy.modifiers[CGMP_GNODE_MODIFIER]
    asset_coll = proxy.CGMP_Asset_Manager.Asset_Collection
    if asset_coll.CGMP_Collection_Manager.Is_Deployed is False:
        if proxy_mode_coll:
            geo_mod["Input_0"] = proxy.CGMP_Asset_Manager.Proxy_Mode
        else:
            geo_mod["Input_0"] = proxy.CGMP_Asset_Manager.Asset_Collection
    else:
        update_proxy_slots(asset_coll)
        if proxy_mode_coll:
            proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{proxy_mode_coll.name}")
        else:
            proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{asset_coll.name}")
        geo_mod["Input_1"] = proxy_slot.Deployed_Proxy
      
def update_deleted_mode_collections(scene): # because custom prop does not fire update if ref object gets deleted
    proxies = [obj for obj in scene.collection.all_objects if obj.CGMP_Asset_Manager.Is_Proxy]
    for obj in proxies:
        gmod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
        if not gmod:
            continue
        if gmod["Input_0"] is None:
            asset_coll = obj.CGMP_Asset_Manager.Asset_Collection
            gmod["Input_0"] = asset_coll
            if asset_coll.CGMP_Collection_Manager.Is_Deployed is True:
                update_proxy_slots(asset_coll)
                gmod["Input_1"] = asset_coll.CGMP_Collection_Manager_Proxy_Slots[0].Deployed_Proxy

class CGMP_Asset_Manager(bpy.types.PropertyGroup):
    Asset_Collection: bpy.props.PointerProperty(type = bpy.types.Collection,name= "Asset Collection")
    Proxy_Mode: bpy.props.PointerProperty(type=bpy.types.Collection, name="Proxy Mode", poll=proxy_mode_collection_poll, update=proxy_mode_collection_update)

    Is_Proxy: bpy.props.BoolProperty(name= "Is Proxy Object", default=False)
    Proxy_Morph_Data: bpy.props.PointerProperty(type= bpy.types.Mesh, name = "Proxy Morph Data")

    Is_Mask_Active : bpy.props.BoolProperty(default= False)
    Is_Real_Mesh: bpy.props.BoolProperty(name= "Is Real Mesh", default=False, update=is_real_mesh_update)
    Is_Shadow : bpy.props.BoolProperty(default= False)
    Is_Morph: bpy.props.BoolProperty(name= "Is Morph", default=False)

    Validate_Attr_NameID: bpy.props.IntProperty(default = -1)
    Validate_Attr_Mask: bpy.props.IntProperty(default = -1)
    Color_Tag: bpy.props.IntProperty(default=0) # default=0 ; asset=1 ; proxy=2; sub_proxy=3 , Morph=5, has_shear=6
    # Observe_Material: bpy.props.PointerProperty(type = bpy.types.Material)

    UV_Map_Count : bpy.props.IntProperty(default=0)

    Stack_Size: bpy.props.IntProperty(name="Stack Size", default=0, min=0, soft_max=10)


def proxy_material_override_poll(self, material):
    # assets = get_mesh_assets_from_proxy(bpy.context.object)
    # for obj in assets:
    #     for mat in obj.data.materials:
    #         if mat == material:
    #             return True
    # return False
    return True

def override_material_update(self, context):
    update_mat_override_node_group(self.id_data)

class CGMP_Asset_Material_Overrides(bpy.types.PropertyGroup):
    Asset_Material: bpy.props.PointerProperty(type = bpy.types.Material)
    Override_Material: bpy.props.PointerProperty(type = bpy.types.Material, poll = proxy_material_override_poll, update=override_material_update) #TODO implemeent useful poll


def repack_uvs_update(self, context):
    proxy = self.id_data
    virt_uv_mod = proxy.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
    if not virt_uv_mod:
        raise ValueError("virtual_uvs modifier not found on object")
    gnode_group = virt_uv_mod.node_group
    if not gnode_group:
        raise ValueError("virtual_uvs modifier node group not found on object")
    for node in gnode_group.nodes:
        if node.name == f"{self.name}_Pack":
            node.mute = not self.Repack_UVs
                
class CGMP_Asset_VirtUal_UVs_Repack(bpy.types.PropertyGroup):
    Repack_UVs: bpy.props.BoolProperty(name= "Repack UVs", default=False, update=repack_uvs_update)


def set_enum_asset_uvs_list(self, context):
    enum_items = [("IGNORE", "IGNORE", ""),]
    asset = self.Asset
    if asset:
        for uv in asset.data.uv_layers:
            enum_items.append((uv.name, uv.name, ""))
    return enum_items

def update_enum_uvs_list(self, context):
    build_virtual_uvs_gNode(self.id_data)

class CGMP_Asset_UVs(bpy.types.PropertyGroup):
    Virtual_UV_Name: bpy.props.StringProperty(name = "Virtual UVs")
    Asset : bpy.props.PointerProperty(type= bpy.types.Object)
    Asset_UVs_List : bpy.props.EnumProperty(items= set_enum_asset_uvs_list, name = "Asset UVs List", update = update_enum_uvs_list, default = None)
    UV_Scale : bpy.props.FloatProperty(default=1.0, min=0.0, soft_max=1.0)


def update_proxy_color(self, context):
    for obj in bpy.data.objects:
        if obj.CGMP_Asset_Manager.Asset_Collection == self.id_data:
            # obj.color = self.ProxyColor
            obj.CGMP_Asset_Manager.Color_Tag = 0

def update_sub_proxy_color(self, context):
    for obj in self.id_data.all_objects:
        if obj.CGMP_Asset_Manager.Is_Proxy is True:
            obj.color = self.SubProxyColor
        
def update_asset_color(self, context):
    for obj in self.id_data.all_objects:
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            # obj.color = self.AssetColor
            obj.CGMP_Asset_Manager.Color_Tag = 0

def update_morph_proxy_color(self, context):
    for obj in self.id_data.all_objects:
        if obj.CGMP_Asset_Manager.Is_Morph is True:
            # obj.color = self.MorphColor
            obj.CGMP_Asset_Manager.Color_Tag = 0
    
def update_shear_proxy_color(self, context):
    if context.window_manager.CGMP_Manager.display_shear is False:
        return
    for obj in self.id_data.all_objects:
        if obj.CGMP_Asset_Manager.Is_Proxy is True and cgmp.has_matrix_shear(obj.matrix_world) is True:
            # obj.color = self.ShearColor
            obj.CGMP_Asset_Manager.Color_Tag = 0
    for obj in bpy.data.objects:
        if obj.CGMP_Asset_Manager.Asset_Collection == self.id_data and cgmp.has_matrix_shear(obj.matrix_world) is True:
            # obj.color = self.ShearColor
            obj.CGMP_Asset_Manager.Color_Tag = 0
                

class CGMP_Collection_Manager(bpy.types.PropertyGroup):
    # gNode : bpy.props.PointerProperty(type = bpy.types.GeometryNodeTree)
    Is_Asset_Collection : bpy.props.BoolProperty(name= "Is Asset Collection", default=False)
    Deployed_Proxy : bpy.props.PointerProperty(type = bpy.types.Object)
    Is_Deployed : bpy.props.BoolProperty(name= "Is Deployed", default=False)
    Master_Asset_Coll : bpy.props.PointerProperty(type=bpy.types.Collection)
    Deployed_Sub_Coll : bpy.props.PointerProperty(type=bpy.types.Collection)
    Is_Shadow : bpy.props.BoolProperty(default=False)
    Shadow_Collection : bpy.props.PointerProperty(type= bpy.types.Collection)

    Base_Collection : bpy.props.PointerProperty(type = bpy.types.Collection)
    Highpoly_Collection : bpy.props.PointerProperty(type = bpy.types.Collection)
    Lowpoly_Collection : bpy.props.PointerProperty(type = bpy.types.Collection)

    Export_All : bpy.props.BoolProperty(default=False)

    ProxyColor : bpy.props.FloatVectorProperty(name = "Proxy Color", subtype="COLOR", size = 4, min = 0.0, max = 1.0, default=(0.025,1.0,0.312,1.0), update=update_proxy_color)
    SubProxyColor : bpy.props.FloatVectorProperty(name = "Sub Proxy Color", subtype="COLOR", size = 4, min = 0.0, max = 1.0, default=(0.426,0,0.053,1.0), update=update_sub_proxy_color) #NOTE set functions seem to be broken
    AssetColor : bpy.props.FloatVectorProperty(name = "Asset Color", subtype="COLOR", size = 4, min = 0.0, max = 1.0, default=(0.327,0.222,1.0,1.0), update=update_asset_color)
    MorphColor : bpy.props.FloatVectorProperty(name = "Morph Color", subtype="COLOR", size = 4, min = 0.0, max = 1.0, default=(0.102,0.456,1.0,1.0), update=update_morph_proxy_color)
    ShearColor : bpy.props.FloatVectorProperty(name = "Morph Color", subtype="COLOR", size = 4, min = 0.0, max = 1.0, default=(1.0,1.0,0.0,1.0), update=update_shear_proxy_color)
    Color_Tag: bpy.props.IntProperty(default=0) # # default=0 ; asset=1 ; deployed=2; asset_child=3, folder=4 , highpoly=5, lowpoly=6 , 7= base
    Standard_Materials: bpy.props.StringProperty(description= "Add material names in order and separated by a comma") # array of material names
    Standard_UVs: bpy.props.StringProperty(description= "Add UV names in order and separated by a comma") # array of uv names
    

class CGMP_Collection_Manager_Proxy_Slots(bpy.types.PropertyGroup):
    Deployed_Proxy: bpy.props.PointerProperty(type=bpy.types.Object, name = "Deployed Mode Proxy")
    Shadow_Collection : bpy.props.PointerProperty(type=bpy.types.Collection)


# !SECTION ####################################################################################
# SECTION operators ###########################################################################

####### proxy management
def create_asset_collection(asset_coll_name: bpy.types.Object, context) -> bpy.types.Collection:
    vault_scene = bpy.data.scenes.get(CGMP_VAULT_SCENE)
    if vault_scene is None:
        vault_scene = bpy.data.scenes.new(CGMP_VAULT_SCENE)
    asset_coll = bpy.data.collections.new(f"CGMP_{asset_coll_name}_ASSET")
    asset_coll.CGMP_Collection_Manager.Is_Asset_Collection = True
    folder_coll = context.window_manager.CGMP_Manager.folder_coll
    if folder_coll:
        folder_coll.children.link(asset_coll)
    else:
        vault_scene.collection.children.link(asset_coll)
    return asset_coll

def create_gNode() -> bpy.types.GeometryNodeTree:
    ### create the asset group
    gnode_group = bpy.data.node_groups.new(name=CGMP_GNODE_GROUP, type= "GeometryNodeTree")
    gnode_group.inputs.new("NodeSocketCollection", "Asset Collection")
    gnode_group.inputs.new("NodeSocketObject", "Deployed Proxy")
    gnode_group.inputs.new("NodeSocketString", "Proxy ID")
    gnode_group.inputs.new("NodeSocketBool", "Use Deployed Proxy")
    gnode_group.inputs.new("NodeSocketBool", "Is Deployed Proxy")
    gnode_group.inputs.new("NodeSocketBool", "Hide Non Mesh Objects")
    gnode_group.inputs.new("NodeSocketBool", "Enable Modifiers")
    # Add nodes 
    gnode_group.outputs.new("NodeSocketGeometry", "Ouput")
    input_node = create_geometry_node(gnode_group, "NodeGroupInput", "gNode Input", "gNode Input", (-438.9, -456.9))
    # input_node.outputs.new("NodeSocketCollection", "Asset Collection", "Input_1")
    node_output = create_geometry_node(gnode_group, "NodeGroupOutput", "gNode Ouptut", "gNode Ouptut", (1801, -428))
    node_asset_coll = create_geometry_node(gnode_group, "GeometryNodeCollectionInfo","Asset Collection", "Asset Collection",(-75, -174.1))
    node_deployed_proxy = create_geometry_node(gnode_group, "GeometryNodeObjectInfo","Deployed Proxy", "Deployed Proxy",(-77, -338))
    node_switch_use_deployed_proxy = create_geometry_node(gnode_group, "GeometryNodeSwitch","Use Deployed Proxy Switch", "Use Deployed Proxy Switch",(184.3, -225.3))
    node_asset_coll_deployed = create_geometry_node(gnode_group, "GeometryNodeCollectionInfo","Asset Collection Deployed", "Asset Collection Deployed",(-73.4, -656.1))
    node_asset_coll_deployed.transform_space = 'RELATIVE'
    node_switch_is_deployed_proxy = create_geometry_node(gnode_group, "GeometryNodeSwitch","Is Deployed Proxy Switch", "Is Deployed Proxy Switch",(428.0, -406.7))

    
    node_switch_only_mesh_data = create_geometry_node(gnode_group, "GeometryNodeSwitch","Display Mesh Data Only Switch", "Display Mesh Data Only Switch",(933, -410))
    node_delete_geometry = create_geometry_node(gnode_group, "GeometryNodeDeleteGeometry","Delete Geometry", "Delete Geometry",(673, -540.1 ))
    node_hide_attribute = create_geometry_node(gnode_group, "GeometryNodeInputNamedAttribute","Hide Attribute", "Hide Attribute",(307.6, -676.3))
    node_hide_attribute.data_type = "BOOLEAN"
    node_hide_attribute.inputs[0].default_value = "CGMP_Mask"

    store_proxy_id_attr = create_geometry_node(gnode_group, "GeometryNodeStoreNamedAttribute", "Proxy ID Attr", "Proxy ID Attr", (1182, -416))
    store_proxy_id_attr.domain = "INSTANCE"
    store_proxy_id_attr.data_type = "BOOLEAN"
    store_proxy_id_attr.inputs[6].default_value = True

    node_realize_instances = create_geometry_node(gnode_group, "GeometryNodeRealizeInstances","Realize Instances", "Realize Instances",(1372, -544))
    node_switch_virtual_mesh = create_geometry_node(gnode_group, "GeometryNodeSwitch","Virtual Mesh Switch", "Virtual Mesh Switch",(1573, -428))

    
    # add links
    gnode_group.links.new(node_asset_coll.inputs["Collection"],input_node.outputs["Asset Collection"])
    gnode_group.links.new(node_asset_coll_deployed.inputs["Collection"],input_node.outputs["Asset Collection"])
    gnode_group.links.new(node_deployed_proxy.inputs[0],input_node.outputs["Deployed Proxy"])
    gnode_group.links.new(node_switch_use_deployed_proxy.inputs[1],input_node.outputs["Use Deployed Proxy"])
    gnode_group.links.new(node_switch_is_deployed_proxy.inputs[1],input_node.outputs["Is Deployed Proxy"])
    gnode_group.links.new(node_switch_use_deployed_proxy.inputs[14], node_asset_coll.outputs["Instances"])
    gnode_group.links.new(node_switch_use_deployed_proxy.inputs[15], node_deployed_proxy.outputs["Geometry"])
    gnode_group.links.new(node_switch_is_deployed_proxy.inputs[14], node_switch_use_deployed_proxy.outputs[6])
    gnode_group.links.new(node_switch_is_deployed_proxy.inputs[15], node_asset_coll_deployed.outputs["Instances"])

    gnode_group.links.new(node_delete_geometry.inputs[1], node_hide_attribute.outputs[3])
    gnode_group.links.new(node_delete_geometry.inputs[0], node_switch_is_deployed_proxy.outputs[6])
    gnode_group.links.new(node_switch_only_mesh_data.inputs[14], node_switch_is_deployed_proxy.outputs[6])
    gnode_group.links.new(node_switch_only_mesh_data.inputs[15], node_delete_geometry.outputs[0]) 
    gnode_group.links.new(node_switch_only_mesh_data.inputs[1], input_node.outputs["Hide Non Mesh Objects"])

    gnode_group.links.new(store_proxy_id_attr.inputs[0],node_switch_only_mesh_data.outputs[6])
    gnode_group.links.new(store_proxy_id_attr.inputs[2],input_node.outputs["Proxy ID"])

    gnode_group.links.new(node_realize_instances.inputs[0],store_proxy_id_attr.outputs[0])
    gnode_group.links.new(node_switch_virtual_mesh.inputs[14],store_proxy_id_attr.outputs[0])
    gnode_group.links.new(node_switch_virtual_mesh.inputs[15],node_realize_instances.outputs[0])
    gnode_group.links.new(node_switch_virtual_mesh.inputs[1],input_node.outputs["Enable Modifiers"])
    gnode_group.links.new(node_switch_virtual_mesh.outputs[6],node_output.inputs[0])
       
    return gnode_group

class CGMP_OT_Asset_Construct(bpy.types.Operator):
    bl_idname = "object.cgmp_asset_construct"
    bl_label = "Construct Asset"
    bl_options = {'REGISTER', 'UNDO'}

    def move_asset_to_asset_coll(proxy, asset, asset_coll):
        user_colls = asset.users_collection
        for ucoll in user_colls:
            ucoll.objects.unlink(asset)
        if proxy.CGMP_Asset_Manager.Proxy_Mode:
            proxy.CGMP_Asset_Manager.Proxy_Mode.objects.link(asset)
        else:
            asset_coll.objects.link(asset)
        asset.select_set(False)
        child_constraint = asset.constraints.get("CGMP_CHILD_OF")
        if child_constraint:
            asset.constraints.remove(child_constraint)
        

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not cgmp.poll_active_mesh(context):
            return False
        isProxy = context.active_object.CGMP_Asset_Manager.Is_Proxy
        if isProxy and context.selected_objects is None:
            return False
        if isProxy and len(context.selected_objects) == 1:
            return False
        return True
        
    def execute(self, context: bpy.types.Context):
        D = bpy.data
        context.active_object.select_set(False)
        a_obj, sel_objs = cgmp.get_selection(context)
        if len(a_obj.users_collection) > 1:
            cgmp.message("check Operator behaviour", "Object Linked Multiple Times", "ERROR")
        coll : bpy.types.Collection = a_obj.users_collection[0]
        if a_obj.CGMP_Asset_Manager.Is_Proxy is True:
            return{"CANCELLED"}
        
        asset_coll = create_asset_collection(a_obj.name, context)   
        proxy_data = D.meshes.new(name=f"{a_obj.name}_PROXY_DATA")
        proxy = D.objects.new(name=f"{a_obj.name}_PROXY", object_data=proxy_data)
        proxy.CGMP_Asset_Manager.Asset_Collection = asset_coll
        proxy.CGMP_Asset_Manager.Is_Proxy = True


        proxy.location = a_obj.location
        proxy.scale = a_obj.scale
        if proxy.rotation_mode == "QUATERNION":
            proxy.rotation_quaternion = a_obj.matrix_basis.to_quaternion()
        elif proxy.rotation_mode == "AXIS_ANGLE":
            proxy.rotation_axis_angle = a_obj.matrix_basis.to_quaternion().to_axis_angle()
        else:
            proxy.rotation_euler = a_obj.matrix_basis.to_euler(proxy.rotation_mode)

        constraint = a_obj.constraints.get("CGMP_CHILD_OF")
        if constraint:
            parent = constraint.target
            a_obj.constraints.remove(constraint)
            add_child_constraint(proxy,parent)
        a_obj.matrix_world.identity()
        asset_coll.objects.link(a_obj)
        coll.objects.unlink(a_obj)
        coll.objects.link(proxy)
        proxy.select_set(True)
        context.view_layer.objects.active = proxy

        gnode_group = bpy.data.node_groups.get(CGMP_GNODE_GROUP)
        if not gnode_group:
            gnode_group = create_gNode()
        gnode_mod = proxy.modifiers.new(name=CGMP_GNODE_MODIFIER, type="NODES")
        gnode_mod.node_group = gnode_group
        gnode_mod["Input_0"] = asset_coll
        gnode_mod["Input_2"] = PROXY_ID_ATTR + proxy.name
        gnode_mod["Input_5"] = True
        proxy.CGMP_Asset_Manager.Is_Mask_Active = True
        gnode_mod["Input_6"] = True
        proxy.CGMP_Asset_Manager.Is_Real_Mesh = True
        update_proxy_modifiers(context)
        return {"FINISHED"}
                
        if a_obj.CGMP_Asset_Manager.Proxy_Mode:
            if a_obj.CGMP_Asset_Manager.Proxy_Mode.CGMP_Collection_Manager.Has_Lowpoly_Marker:
        # apply the material and uvs standards operators. make sure poll is correct
                if asset_coll.CGMP_Collection_Manager.Standard_UVs != "":
                    bpy.ops.object.set_standard_uvs({"active_object": a_obj, "selected_objects": sel_objs}, use_proxy_coll=True)
                if asset_coll.CGMP_Collection_Manager.Standard_Materials != "":
                    bpy.ops.object.set_standard_material({"active_object": a_obj,"selected_objects": sel_objs},  use_proxy_coll=True)
            
        update_proxy_modifiers(context)
        return {'FINISHED'}


class CGMP_OT_Create_Proxy(bpy.types.Operator):
    bl_idname = "object.cgmp_create_proxy_from_asset"
    bl_label = "Create a proxy from asset"
    bl_options = {'REGISTER', 'UNDO'}

    

    @classmethod
    def poll(self, context: bpy.types.Context):
        a_obj, sel_objs = cgmp.get_selection(context)
        if len(sel_objs) == 0:
            return False
        for obj in sel_objs:
            if obj.type != "MESH" or obj.CGMP_Asset_Manager.Is_Proxy is True:
                return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)
    
    def draw(self, context):
        layout = self.layout
        layout.prop(context.window_manager.CGMP_Manager, "asset_coll", icon="COLLECTION_COLOR_06")
        
    def execute(self, context: bpy.types.Context):
        a_obj, sel_objs = cgmp.get_selection(context)
        asset_coll = context.window_manager.CGMP_Manager.asset_coll
        if not asset_coll:
            return {'CANCELLED'}
        for obj in sel_objs:
            obj.CGMP_Asset_UVs.clear()
            obj.CGMP_Asset_Material_Overrides.clear()
            gnode_mod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
            virt_uv_mod = obj.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
            mat_override_mod = obj.modifiers.get(CGMP_MATERIAL_OVERRIDE_MODIFIER)
            if virt_uv_mod:
                obj.modifiers.remove(virt_uv_mod)
            if mat_override_mod:
                obj.modifiers.remove(mat_override_mod)
            if gnode_mod:
                obj.modifiers.remove(gnode_mod)
            gnode_mod = obj.modifiers.new(name=CGMP_GNODE_MODIFIER, type="NODES")
            gnode_mod.node_group = bpy.data.node_groups[CGMP_GNODE_GROUP]
            obj.CGMP_Asset_Manager.Is_Proxy = True
            obj.CGMP_Asset_Manager.Asset_Collection = asset_coll
            proxy_mode = asset_coll
            if a_obj.CGMP_Asset_Manager.Proxy_Mode:
                gnode_mod["Input_0"] = a_obj.CGMP_Asset_Manager.Proxy_Mode
                proxy_mode = a_obj.CGMP_Asset_Manager.Proxy_Mode
            else:
                gnode_mod["Input_0"] = asset_coll
            gnode_mod["Input_2"] = PROXY_ID_ATTR + obj.name
            gnode_mod["Input_5"] = True
            obj.CGMP_Asset_Manager.Is_Mask_Active = True
            gnode_mod["Input_6"] = True
            obj.CGMP_Asset_Manager.Is_Real_Mesh = True
            if asset_coll.CGMP_Collection_Manager.Is_Deployed:
                proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(proxy_mode.name)
                gnode_mod["Input_1"] = proxy_slot.Deployed_Proxy
                gnode_mod["Input_3"] = True
            sort_modifier_stack(obj)
        return {'FINISHED'}


class CGMP_OT_Transmute_Proxy(bpy.types.Operator):
    '''Assigns selected proxies to another asset collection. Also respects high, low, base mode if present'''
    bl_idname = "object.cgmp_transmute_proxies"
    bl_label = "Transmute Proxies"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if context.object.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        if not context.object in context.selected_objects:
            return False
        if len(context.selected_objects) < 2:
            return False
        for obj in context.selected_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is False:
                return False
            if obj.CGMP_Asset_Manager.Is_Morph is True:
                return False
            if obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.Is_Deployed:
                return False
        return True

    
    def execute(self, context):  
        src_proxy = context.object
        sel_objects = context.selected_objects
        sel_objects.remove(src_proxy)
        src_asset_coll = src_proxy.CGMP_Asset_Manager.Asset_Collection
        base_coll = src_asset_coll.CGMP_Collection_Manager.Base_Collection
        hi_coll = src_asset_coll.CGMP_Collection_Manager.Highpoly_Collection
        lo_coll = src_asset_coll.CGMP_Collection_Manager.Lowpoly_Collection
        for obj in sel_objects:
            mode = obj.CGMP_Asset_Manager.Proxy_Mode
            gmod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
            obj.CGMP_Asset_Manager.Asset_Collection = src_asset_coll # NOTE must be set before adjusting modifier (interference from update deleted mode coll)
            if mode:
                if mode.name.endswith("_BASE") and base_coll:
                    gmod["Input_0"] = base_coll
                    obj.CGMP_Asset_Manager.Proxy_Mode = base_coll
                elif mode.name.endswith("_HIGH") and hi_coll:
                    gmod["Input_0"] = hi_coll
                    obj.CGMP_Asset_Manager.Proxy_Mode = hi_coll
                elif mode.name.endswith("_LOW") and lo_coll:
                    gmod["Input_0"] = lo_coll
                    obj.CGMP_Asset_Manager.Proxy_Mode = lo_coll
                else:
                    gmod["Input_0"] = src_asset_coll
                    obj.CGMP_Asset_Manager.Proxy_Mode = None
            else:
                gmod["Input_0"] = src_asset_coll
                obj.CGMP_Asset_Manager.Proxy_Mode = None

            gmod["Input_1"] = ""
            gmod["Input_2"] = f"{PROXY_ID_ATTR}{obj.name}"
            gmod["Input_3"] = False
            gmod["Input_4"] = False
            obj.CGMP_Asset_Manager.Validate_Attr_NameID = -1
            obj.CGMP_Asset_Manager.Validate_Attr_Mask = -1
            # update_proxy_modifiers(context)
        return {'FINISHED'}


class CGMP_OT_Delete_Asset_Collection(bpy.types.Operator):
    bl_idname = "collection.cgmp_delete_asset_collection"
    bl_label = "Delete Asset Collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):

        if not context.collection.CGMP_Collection_Manager.Is_Asset_Collection:
            return False
        if context.collection.CGMP_Collection_Manager.Is_Deployed is True:
            return False
        return True

    def execute(self, context):  
        asset_coll = context.collection
        proxies = [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Asset_Collection == asset_coll]
        count = len(proxies)
        if proxies:
            for obj in reversed(proxies):
                bpy.data.objects.remove(obj)
            cgmp.message(f"{count} Proxies have been deleted")
        bpy.data.collections.remove(asset_coll)
        return {'FINISHED'}


class CGMP_OT_Toggle_Proxy_Maskable_Assets(bpy.types.Operator):
    bl_idname = "object.cgmp_toggle_proxy_maskable_assets"
    bl_label = "Toggle Proxy Maskable Assets"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if not context.object.CGMP_Asset_Manager.Is_Proxy:
            return False
        for obj in context.selected_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is False:
                return False
        return True
    
    def execute(self, context):
        a_obj = context.object
        a_obj.select_set(True)
        proxies = [obj for obj in context.selected_objects if obj.CGMP_Asset_Manager.Is_Proxy]
        is_mask_active = a_obj.CGMP_Asset_Manager.Is_Mask_Active
        for obj in proxies:
            if is_mask_active: 
                obj.CGMP_Asset_Manager.Is_Mask_Active = False
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_5"] = False
            if not is_mask_active: 
                obj.CGMP_Asset_Manager.Is_Mask_Active = True
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_5"] = True
        update_proxy_modifiers(context)         
        return {'FINISHED'}


class CGMP_OT_Toggle_Proxy_Modifiers(bpy.types.Operator):
    bl_idname = "object.cgmp_toggle_proxy_modifier"
    bl_label = "Toggle Proxy Modifier"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if not context.object.CGMP_Asset_Manager.Is_Proxy:
            return False
        for obj in context.selected_objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is False:
                return False
        return True
    
    def execute(self, context):
        a_obj = context.object
        a_obj.select_set(True)
        proxies = [obj for obj in context.selected_objects if obj.CGMP_Asset_Manager.Is_Proxy]
        is_real_mesh = a_obj.CGMP_Asset_Manager.Is_Real_Mesh
        for obj in proxies:
            if is_real_mesh: 
                obj.CGMP_Asset_Manager.Is_Real_Mesh = False
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_6"] = False
            if not is_real_mesh: 
                obj.CGMP_Asset_Manager.Is_Real_Mesh = True
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_6"] = True
        update_proxy_modifiers(context)         
        return {'FINISHED'}


class CGMP_OT_Proxy_Quality_Mode(bpy.types.Operator):
    bl_idname = "object.cgmp_proxy_quality_mode"
    bl_label = "Proxy Quality Mode"
    bl_options = {'REGISTER', 'UNDO'}

    mode : bpy.props.IntProperty(default=0)

    @classmethod
    def poll(self, context: bpy.types.Context):
        return True
    
    def execute(self, context):
        if self.mode == 0:
            for obj in [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Is_Proxy]:
                obj.CGMP_Asset_Manager.Is_Real_Mesh = False
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_6"] = False
                obj.CGMP_Asset_Manager.Is_Mask_Active = False
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_5"] = False
        if self.mode == 1:
            for obj in [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Is_Proxy]:
                obj.CGMP_Asset_Manager.Is_Real_Mesh = True
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_6"] = True
                obj.CGMP_Asset_Manager.Is_Mask_Active = True
                obj.modifiers[CGMP_GNODE_MODIFIER]["Input_5"] = True
        return {'FINISHED'}


class CGMP_OT_Proxy_Recursive_Mode_set(bpy.types.Operator):
    bl_idname = "object.cgmp_proxy_recursive_mode_set"
    bl_label = "Set modes of subproxies"
    bl_options = {'REGISTER', 'UNDO'}

    mode : bpy.props.StringProperty(default="None")

    @classmethod
    def poll(self, context: bpy.types.Context):
        proxy = context.object
        if not proxy:
            return False
        if proxy.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        for coll in bpy.data.collections:
            if coll.CGMP_Collection_Manager.Is_Deployed is True:
                return False
        return True
    
    def execute(self, context):
        proxy = context.object
        sub_proxies = get_sub_proxies_recursive_from_proxy(proxy)
        for sub_prox in reversed(sub_proxies):
            if self.mode == "None":
                sub_prox.CGMP_Asset_Manager.Proxy_Mode = None
                continue
            asset_coll = sub_prox.CGMP_Asset_Manager.Asset_Collection
            sub_prox.CGMP_Asset_Manager.Proxy_Mode = asset_coll.CGMP_Collection_Manager[self.mode]
        return {'FINISHED'}


class CGMP_OT_Proxy_Mode_Set_Global(bpy.types.Operator):
    bl_idname = "object.cgmp_proxy_mode_set_global"
    bl_label = "Proxy Mode Set Global"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not cgmp.poll_active_mesh(context):
            return False
        return context.object.CGMP_Asset_Manager.Is_Proxy
    
    def execute(self, context):
        asset_coll = context.object.CGMP_Asset_Manager.Asset_Collection
        proxy_mode_coll = context.object.CGMP_Asset_Manager.Proxy_Mode
        proxies = [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Asset_Collection == asset_coll and obj.CGMP_Asset_Manager.Is_Proxy]
        for proxy in proxies:
            proxy.CGMP_Asset_Manager.Proxy_Mode = proxy_mode_coll
            gmod = proxy.modifiers[CGMP_GNODE_MODIFIER]
            if asset_coll.CGMP_Collection_Manager.Is_Deployed is False:
                if proxy_mode_coll:
                    gmod["Input_0"] = proxy_mode_coll
                else:
                    gmod["Input_0"] = proxy.CGMP_Asset_Manager.Asset_Collection
            else:
                if proxy_mode_coll:
                    proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{proxy_mode_coll.name}")
                else:
                    proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{asset_coll.name}")
                gmod["Input_1"] = proxy_slot.Deployed_Proxy
        # update_proxy_modifiers(context)
        return {'FINISHED'}


######## proxy deployment
class CGMP_OT_Proxy_Deploy(bpy.types.Operator):
    bl_idname = "object.cgmp_proxy_deploy"
    bl_label = "Deploy proxy"
    bl_options = {'REGISTER', 'UNDO'}


    @classmethod
    def poll(self, context: bpy.types.Context):
        if context.scene.name == CGMP_VAULT_SCENE:
            return False
        if not cgmp.poll_active_mesh(context):
            return False
        if not context.active_object.CGMP_Asset_Manager.Is_Proxy:
            return False
        if context.active_object.CGMP_Asset_Manager.Is_Morph is True:
            return False
        if context.active_object.modifiers.find(CGMP_GNODE_MODIFIER) == -1:
            return False
        return True
    
    def execute(self, context: bpy.types.Context):
        # setup
        proxy = context.active_object
        asset_coll = proxy.CGMP_Asset_Manager.Asset_Collection
        mode_coll = None
        ## if already deployed elsewhere -> undo
        if asset_coll.CGMP_Collection_Manager.Is_Deployed:
            if asset_coll.CGMP_Collection_Manager.Deployed_Sub_Coll:
                bpy.ops.collection.cgmp_proxy_undeploy(asset_coll_name = asset_coll.CGMP_Collection_Manager.Deployed_Sub_Coll.name)
            else: 
                bpy.ops.collection.cgmp_proxy_undeploy(asset_coll_name = asset_coll.name)
        asset_coll.CGMP_Collection_Manager.Is_Deployed = True
        asset_coll.CGMP_Collection_Manager.Deployed_Proxy = proxy
        mode_coll = proxy.CGMP_Asset_Manager.Proxy_Mode
        if mode_coll:
            mode_coll.CGMP_Collection_Manager.Is_Deployed = True
            mode_coll.CGMP_Collection_Manager.Master_Asset_Coll = asset_coll
            asset_coll.CGMP_Collection_Manager.Deployed_Sub_Coll = mode_coll
            deployed_coll = mode_coll
        else:
            deployed_coll = asset_coll
        proxy_user_coll : bpy.types.Collection = proxy.users_collection
        proxy_user_coll = [coll for coll in proxy_user_coll if coll.CGMP_Collection_Manager.Is_Shadow is False]
        if len(proxy_user_coll) > 1:
            cgmp.message("check Operator behaviour", f"Object Linked Multiple Times on {proxy.name}", "ERROR")
        proxy_user_coll = proxy_user_coll[0]

        # handle linking and transform assets in asset collection
        proxy_user_coll.objects.unlink(proxy)
        proxy_user_coll.children.link(deployed_coll)
        for asset in asset_coll.all_objects:
            add_child_constraint(asset, proxy)

        # handle proxy gnode transforms
        ## create shadow collection and proxy slots
        shadow_coll = bpy.data.collections.new(f"SHADOW_{asset_coll.name}")
        shadow_coll.CGMP_Collection_Manager.Is_Shadow = True
        asset_coll.CGMP_Collection_Manager.Shadow_Collection = shadow_coll
        update_shadow_collection(asset_coll)
        update_proxy_slots(asset_coll)
        ## adjust deployed proxy
        gmod = proxy.modifiers.get(CGMP_GNODE_MODIFIER)
        gmod["Input_4"] = True
        if proxy.CGMP_Asset_Manager.Proxy_Mode:
            proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{mode_coll.name}")
            gmod["Input_0"] = proxy_slot.Shadow_Collection
        else:
            proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{asset_coll.name}")
            gmod["Input_0"] = proxy_slot.Shadow_Collection

        ## adjust undeployed proxy siblings
        undep_proxies = [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Asset_Collection == asset_coll and obj.CGMP_Asset_Manager.Is_Proxy is True and obj != proxy]

        for obj in undep_proxies:
            if obj.CGMP_Asset_Manager.Proxy_Mode:
                proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{obj.CGMP_Asset_Manager.Proxy_Mode.name}")
            else:
                proxy_slot = asset_coll.CGMP_Collection_Manager_Proxy_Slots.get(f"SHADOW_{asset_coll.name}")
            gmod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
            if not gmod:
                print(obj)
            gmod["Input_1"] = proxy_slot.Deployed_Proxy
            gmod["Input_3"] = True

        # handle selection 
        bpy.ops.object.select_all(action = "DESELECT")
        context.view_layer.objects.active = None
        obj = None
        if deployed_coll:
            for obj in deployed_coll.all_objects:
                obj.select_set(True)
            set_active_collection(deployed_coll, context)
        else:
            for obj in asset_coll.all_objects:
                obj.select_set(True)
            set_active_collection(asset_coll, context)
        if obj:
            context.view_layer.objects.active = obj
        update_proxy_modifiers(context)
        return {'FINISHED'}


class CGMP_OT_Proxy_Undeploy(bpy.types.Operator):
    bl_idname = "collection.cgmp_proxy_undeploy"
    bl_label = "Undeploy proxy"
    bl_options = {'REGISTER', 'UNDO'}

    asset_coll_name : bpy.props.StringProperty(default="")

    @classmethod
    def poll(self, context: bpy.types.Context):       
        # if context.scene.name == CGMP_VAULT_SCENE:
        #     return False
        # if context.object is None:
        #     return False
        # if get_deployed_parent_asset_coll(context.object) is None:
        #     return False
        return True
    
    def execute(self, context: bpy.types.Context):
        def undeploy(context, deployed_coll):
            # recursively undeploy sub proxies
            if deployed_coll.children is not None:
                for child in deployed_coll.children:
                    undeploy(context, child)
            if deployed_coll.CGMP_Collection_Manager.Is_Deployed is False:
                return
            # setup
            asset_coll = deployed_coll.CGMP_Collection_Manager.Master_Asset_Coll
            if not asset_coll:
                asset_coll = deployed_coll
            proxy_parent_coll = None
            for child_coll in context.scene.collection.children_recursive:
                if deployed_coll.name in child_coll.children:
                    proxy_parent_coll = child_coll
                    break
            else:
                proxy_parent_coll = context.scene.collection
            proxy = asset_coll.CGMP_Collection_Manager.Deployed_Proxy
            # handle asset transform in asset coll  
            for obj in asset_coll.all_objects:
                constraint = obj.constraints.get("CGMP_CHILD_OF")
                if constraint:
                    obj.constraints.remove(constraint)
            # handle proxy settings and proxy_slots
            undep_proxies = [obj for obj in bpy.data.objects if obj.CGMP_Asset_Manager.Asset_Collection == asset_coll  and obj.CGMP_Asset_Manager.Is_Proxy is True]
            for obj in undep_proxies:
                gmod = obj.modifiers.get(CGMP_GNODE_MODIFIER)
                gmod["Input_0"] = obj.CGMP_Asset_Manager.Proxy_Mode if obj.CGMP_Asset_Manager.Proxy_Mode else asset_coll
                gmod["Input_1"] = None
                gmod["Input_3"] = False
            gmod = proxy.modifiers[CGMP_GNODE_MODIFIER]
            gmod["Input_0"] = proxy.CGMP_Asset_Manager.Proxy_Mode if proxy.CGMP_Asset_Manager.Proxy_Mode else asset_coll
            gmod["Input_4"] = False
            update_proxy_slots(asset_coll)
            shadow_coll = asset_coll.CGMP_Collection_Manager.Shadow_Collection
            for child in reversed(shadow_coll.children_recursive):
                bpy.data.collections.remove(child)
            bpy.data.collections.remove(shadow_coll)
            for proxy_slot in asset_coll.CGMP_Collection_Manager_Proxy_Slots:
                bpy.data.objects.remove(proxy_slot.Deployed_Proxy)
            asset_coll.CGMP_Collection_Manager_Proxy_Slots.clear()
            # handle linking and correct property settings 
            proxy_parent_coll.children.unlink(deployed_coll)
            proxy_parent_coll.objects.link(proxy)
            asset_coll.CGMP_Collection_Manager.Is_Deployed = False
            asset_coll.CGMP_Collection_Manager.Deployed_Sub_Coll = None
            deployed_coll.CGMP_Collection_Manager.Is_Deployed = False
            deployed_coll.CGMP_Collection_Manager.Master_Asset_Coll = None
            # handle selection
            bpy.ops.object.select_all(action = "DESELECT")
            proxy.select_set(True)
            context.view_layer.objects.active = proxy
            set_active_collection(proxy_parent_coll, context)

            
        if self.asset_coll_name != "":
            deployed_coll = bpy.data.collections.get(self.asset_coll_name)
        else:
            deployed_coll = get_deployed_parent_coll(context.object, context.scene)
            # print(context.object)
            if not deployed_coll:
                print("invalid object. has no asset coll")
                return{'CANCELLED'}
            if deployed_coll.CGMP_Collection_Manager.Is_Deployed is False:
                print("selected a non deployed collection. cancelled")
                return{'CANCELLED'}
        undeploy(context, deployed_coll)
        update_proxy_modifiers(context)
            
        return {'FINISHED'}


class CGMP_OT_Proxy_Undeploy_All(bpy.types.Operator):
    bl_idname = "object.cgmp_proxy_undeploy_all"
    bl_label = "Undeploy all proxies"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):    
        vault = bpy.data.scenes.get(CGMP_VAULT_SCENE)
        if context.scene == vault:
            return False
        if not vault:
            return False
        for coll in vault.collection.children_recursive:
            if coll.CGMP_Collection_Manager.Is_Deployed:
                return True
        return False
    
    def execute(self, context: bpy.types.Context):
        def find_deployed_parent_coll(collection, dep_colls):
            if collection.CGMP_Collection_Manager.Is_Deployed is True:
                dep_colls.append(collection)
                return
            for child_coll in collection.children:
                find_deployed_parent_coll(child_coll, dep_colls)

        vault = bpy.data.scenes.get(CGMP_VAULT_SCENE)
        deployed_parent_colls = []
        find_deployed_parent_coll(vault.collection, deployed_parent_colls)
        for coll in deployed_parent_colls:
            bpy.ops.collection.cgmp_proxy_undeploy(asset_coll_name = coll.name)
        # update_proxy_modifiers(context)     
        return {'FINISHED'}


########### workflow
class CGMP_OT_Create_Game_Asset_Structure(bpy.types.Operator):
    bl_idname = "collection.cgmp_game_asset_structure"
    bl_label = "Create Game Asset Structure"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        coll = context.collection 
        if not coll:
            return False
        if context.scene.collection == coll:
            return False
        # if coll.CGMP_Collection_Manager.Is_Asset_Collection is True: 
        #     return False
        asset_coll = get_asset_coll_from_child(coll)
        if not asset_coll and coll.CGMP_Collection_Manager.Is_Asset_Collection is False:
            return False 
        if coll.CGMP_Collection_Manager.Is_Asset_Collection is True:
            asset_coll = coll
        if asset_coll:
            if asset_coll.CGMP_Collection_Manager.Base_Collection or asset_coll.CGMP_Collection_Manager.Highpoly_Collection or asset_coll.CGMP_Collection_Manager.Lowpoly_Collection:
             return False
        return True
        # return context.collection.CGMP_Collection_Manager.Is_Asset_Collection
    
    def execute(self, context):
        coll = context.collection
        if coll.CGMP_Collection_Manager.Is_Asset_Collection is True:
            asset_coll = coll
        else:
            asset_coll = get_asset_coll_from_child(coll)
        base_coll = bpy.data.collections.new(f"{coll.name}_BASE")
        asset_coll.CGMP_Collection_Manager.Base_Collection = base_coll
        hi_coll = bpy.data.collections.new(f"{coll.name}_HIGH")
        asset_coll.CGMP_Collection_Manager.Highpoly_Collection = hi_coll
        lo_coll = bpy.data.collections.new(f"{coll.name}_LOW")
        asset_coll.CGMP_Collection_Manager.Lowpoly_Collection = lo_coll
        for obj in reversed(coll.objects):
            base_coll.objects.link(obj)
            coll.objects.unlink(obj)
        for child_coll in reversed(coll.children):
            base_coll.children.link(child_coll)
            coll.children.unlink(child_coll)
        coll.children.link(base_coll)
        coll.children.link(hi_coll)
        coll.children.link(lo_coll)
        return {'FINISHED'}


class CGMP_OT_Toggle_Collection_Type(bpy.types.Operator):
    bl_idname = "collection.cgmp_toggle_type"
    bl_label = "Toggle Collection Type"
    bl_options = {'REGISTER', 'UNDO'}

    type : bpy.props.StringProperty(default="")

    @classmethod
    def poll(self, context):
        coll = context.collection
        if coll.CGMP_Collection_Manager.Is_Asset_Collection:
            return False
        if not get_asset_coll_from_child(coll):
            return False
        return True
    
    def execute(self, context):
        coll = context.collection
        asset_coll = get_asset_coll_from_child(coll)
        coll_prop_types = ["Base_Collection", "Highpoly_Collection", "Lowpoly_Collection"]
        for prop in coll_prop_types:
            type_coll = asset_coll.CGMP_Collection_Manager[prop]
            if coll == type_coll and prop != self.type: # if coll is already assigned to a type (ignore the type that should be toggled)
                asset_coll.CGMP_Collection_Manager[prop] = None
            elif prop == self.type:
                if coll == asset_coll.CGMP_Collection_Manager[prop]: # if collection already assigned -> remove
                    asset_coll.CGMP_Collection_Manager[prop] = None
                else:
                    asset_coll.CGMP_Collection_Manager[prop] = coll
                    #TODO remove collection types from child or parent 
        # handle names
        for prop in coll_prop_types:
            type_coll = asset_coll.CGMP_Collection_Manager[prop]
            if not type_coll:
                continue 
            if prop == "Base_Collection":
                if "_HIGH" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_HIGH", "_BASE")
                if "_LOW" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_LOW", "_BASE")
                if type_coll.name.endswith("_BASE") is False:
                    type_coll.name = type_coll.name + "_BASE"
            if prop == "Highpoly_Collection":
                if "_BASE" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_BASE", "_HIGH")
                if "_LOW" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_LOW", "_HIGH")
                if type_coll.name.endswith("_HIGH") is False:
                    type_coll.name = type_coll.name + "_HIGH"
            if prop == "Lowpoly_Collection":
                if "_HIGH" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_HIGH", "_LOW")
                if "_BASE" in type_coll.name:
                    type_coll.name = type_coll.name.replace("_BASE", "_LOW")
                if type_coll.name.endswith("_LOW") is False:
                    type_coll.name = type_coll.name + "_LOW"
                
                    
        update_cgmp_colors(context.scene)
        return {'FINISHED'}


def set_collection_visibility(coll_name, view_layer, exclude = False, layer_hide_viewport = False, hide_viewport = False):
    layer_coll = cgmp.get_layer_collection(view_layer.layer_collection, coll_name)
    coll = bpy.data.collections.get(coll_name)
    layer_coll.exclude = exclude
    layer_coll.hide_viewport = layer_hide_viewport
    coll.hide_viewport = hide_viewport

class CGMP_OT_Reveal_Assets(bpy.types.Operator):
    bl_idname = "object.cgmp_reveal_assets"
    bl_label = "CGMP Reveal Assets"
    bl_options = {'REGISTER', 'UNDO'}
    

    @classmethod
    def poll(self, context):
        if not context.object:
            return False
        if context.object.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        return True

    def execute(self, context):
        proxy = context.active_object
        mode_coll = proxy.CGMP_Asset_Manager.Proxy_Mode
        asset_coll = proxy.CGMP_Asset_Manager.Asset_Collection

        context.window.scene = bpy.data.scenes[CGMP_VAULT_SCENE]
        bpy.ops.object.select_all(action = "DESELECT")
        context.view_layer.objects.active = None
        if mode_coll:
            view_coll = mode_coll
        else:
            view_coll = asset_coll
        coll_chain = cgmp.get_collection_hierarchy(bpy.data.scenes[CGMP_VAULT_SCENE].collection, view_coll) + [view_coll]
        coll_chain.extend([coll for coll in view_coll.children_recursive])
        for coll in coll_chain:
            set_collection_visibility(coll.name, bpy.data.scenes[CGMP_VAULT_SCENE].view_layers[0])
        for obj in view_coll.all_objects:
            obj.hide_set(False)
            obj.hide_viewport = False
            obj.select_set(True)
        set_active_collection(view_coll, context)

        bpy.ops.view3d.view_selected(use_all_regions=False)
        
        return {'FINISHED'}


class CGMP_OT_Set_Names(bpy.types.Operator):
    bl_idname = "object.cgmp_set_names"
    bl_label = "Set High and Lowpoly Names"
    bl_options = {'REGISTER', 'UNDO'}

    # recursive: bpy.props.BoolProperty(default=False)
    
    @classmethod
    def poll(self, context: bpy.types.Context):
        coll = context.collection
        if coll.CGMP_Collection_Manager.Is_Asset_Collection is False:
            return False
        if coll.CGMP_Collection_Manager.Is_Deployed is True:
            return False
        return True

    def execute(self, context):  
        asset_coll = context.collection
        lowpoly_coll =  asset_coll.CGMP_Collection_Manager.Lowpoly_Collection
        highpoly_coll = asset_coll.CGMP_Collection_Manager.Highpoly_Collection
        ignore_colls = []
        if lowpoly_coll:
            for obj in lowpoly_coll.all_objects:
                if "_LOW" in obj.name:
                    continue
                if "_HIGH" in obj.name:
                    obj.name = obj.name.replace("_HIGH", "_LOW")
                else:
                    if re.search(r"\.\d+$", obj.name):
                        obj.name = obj.name[:-4] + "_LOW"
                    else:
                        obj.name = obj.name + "_LOW"
            # ignore_colls.extend([coll for coll in lowpoly_coll.children_recursive])
            # ignore_colls.append(lowpoly_coll)
        if highpoly_coll:
            for obj in highpoly_coll.all_objects:
                if "_HIGH" in obj.name:
                    continue
                if "_LOW" in obj.name:
                    obj.name = obj.name.replace("_LOW", "_HIGH")
                else:
                    if re.search(r"\.\d+$", obj.name):
                        obj.name = obj.name[:-4] + "_HIGH"
                    else:
                        obj.name = obj.name + "_HIGH"
            # ignore_colls.extend([coll for coll in highpoly_coll.children_recursive])
            # ignore_colls.append(highpoly_coll)
        # for coll in asset_coll.children_recursive:
        #     if coll not in ignore_colls:
        #         for obj in coll.objects:
        #             if "_HIGH" in obj.name:
        #                 obj.name = obj.name.replace("_HIGH", "")
        #             if "_LOW" in obj.name:
        #                 obj.name = obj.name.replace("_LOW", "")
        #             if "_BASE" in obj.name:
        #                 obj.name = obj.name.replace("_BASE", "")
        #             if re.search(r"\.\d+$", obj.name):
        #                 #TODO maybe create another operator which assigns name by collection name
                        
        return {'FINISHED'}


def set_standard_materials(obj_list, material_names_list, standard_materials):
    proxy_mat = bpy.data.materials.get("proxy_mat")
    if not proxy_mat:
        proxy_mat = bpy.data.materials.new("proxy_mat")
        proxy_mat.diffuse_color = (1.0, 0.0, 0.972,1.0)
    for obj in obj_list:
        if obj.CGMP_Asset_Manager.Is_Proxy is True and obj.CGMP_Asset_Manager.Is_Morph is False:
            continue
        for index, mat_slot in enumerate(obj.material_slots):
            if not mat_slot.material:
                mat_slot.material = proxy_mat
            if mat_slot.material.name not in material_names_list:
                if index == 0:
                    mat_slot.material = standard_materials[0]
                else: 
                    mat_slot.material = proxy_mat
        if not obj.material_slots:
            obj.data.materials.append(standard_materials[0])
                
class CGMP_OT_Set_Standard_Material(bpy.types.Operator):
    bl_idname = "object.set_standard_material"
    bl_label = "Set the standard material"
    bl_options = {'REGISTER', 'UNDO'}

    use_proxy_coll : bpy.props.BoolProperty(default=False)

    @classmethod
    def poll(self, context: bpy.types.Context):
        sel_obj = context.selected_objects
        if not sel_obj:
            return None
        if not context.object:
            return False
        parent_asset_colls = set()
        for obj in sel_obj:
            if obj.name in context.scene.collection.objects:
                return False
            coll = get_asset_coll_from_obj(obj)
            if coll:
                parent_asset_colls.add(coll)
        if len(parent_asset_colls) != 1:
            return False
        mats = get_names_from_string(parent_asset_colls.pop().CGMP_Collection_Manager.Standard_Materials)
        if not mats:
            return False
        return True

    def execute(self, context):  
        if self.use_proxy_coll is True:
            asset_coll = context.object.CGMP_Asset_Manager.Asset_Collection
        else:
            asset_coll = get_asset_coll_from_obj(context.object)
        material_names_list = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_Materials)
        standard_materials = [bpy.data.materials.get(mat_name) for mat_name in material_names_list]
        for index,mat in enumerate(standard_materials):
            if not mat:
                mat = bpy.data.materials.new(material_names_list[index])
        sel_obj = [obj for obj in context.selected_objects if obj.type == "MESH"]
        set_standard_materials(sel_obj, material_names_list, standard_materials)  
        return {'FINISHED'}


class CGMP_OT_Set_Standard_Material_All(bpy.types.Operator):
    bl_idname = "object.set_standard_material_all"
    bl_label = "Set the standard Material"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        asset_coll = context.collection
        if not asset_coll:
            return False
        if asset_coll.CGMP_Collection_Manager.Is_Asset_Collection is False or asset_coll.CGMP_Collection_Manager.Is_Deployed is True:
            return False
        mats = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_Materials)
        if not mats:
            return False
        return True

    def execute(self, context):  
        asset_coll = context.collection
        material_names_list = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_Materials)
        standard_materials = [bpy.data.materials.get(mat_name) for mat_name in material_names_list]
        for index,mat in enumerate(standard_materials):
            if not mat:
                mat = bpy.data.materials.new(material_names_list[index])
        low_coll = asset_coll.CGMP_Collection_Manager.Lowpoly_Collection 
        assets = []
        if not low_coll:
            assets = [obj for obj in asset_coll.all_objects if obj.type == "MESH"]
        else:
            assets = [obj for obj in low_coll.all_objects if obj.type == "MESH"]
        set_standard_materials(assets, material_names_list, standard_materials)  
        return {'FINISHED'}


def set_standard_uvs(obj, uv_list):
    stack_size = len(obj.data.uv_layers) - 1
    for index, uv_name in enumerate(uv_list):
        if index > stack_size:
            obj.data.uv_layers.new(name = uv_name)
        if uv_name != obj.data.uv_layers[index].name:
            obj.data.uv_layers[index].name = uv_name
 
class CGMP_OT_Set_Standard_UVs(bpy.types.Operator):
    '''Set the standard uvs to selected objects in asset coll'''
    bl_idname = "object.set_standard_uvs"
    bl_label = "Set the standard uvs in asset collection"
    bl_options = {'REGISTER', 'UNDO'}

    use_proxy_coll : bpy.props.BoolProperty(default=False)

    @classmethod
    def poll(self, context: bpy.types.Context):
        sel_obj = context.selected_objects
        if not sel_obj:
            return False
        if not context.object:
            return False
        parent_asset_colls = set()
        for obj in sel_obj:
            if obj.name in context.scene.collection.objects:
                return False
            coll = get_asset_coll_from_obj(obj)
            if coll:
                parent_asset_colls.add(coll)
        if len(parent_asset_colls) != 1:
            print("dg")
            return False
        uv_list = get_names_from_string(parent_asset_colls.pop().CGMP_Collection_Manager.Standard_UVs)
        if not uv_list:
            return False
        return True

    def execute(self, context):  
        if self.use_proxy_coll:
            asset_coll = context.object.CGMP_Asset_Manager.Asset_Collection # when called from operator assume sel_objects are in vault scene
        else:
            asset_coll = get_asset_coll_from_obj(context.object)
        uv_list = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_UVs)
        sel_objs = [obj for obj in context.selected_objects if obj.type == "MESH"]
        for obj in sel_objs:
            set_standard_uvs(obj, uv_list)
        return {'FINISHED'}


class CGMP_OT_Set_Standard_UVs_All(bpy.types.Operator):
    '''Set the standard uvs to all objects in asset coll'''
    bl_idname = "object.set_standard_uvs_all"
    bl_label = "Set the standard uvs in asset collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        asset_coll = context.collection
        if not asset_coll:
            return False
        uv_list = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_UVs)
        if not uv_list:
            return False
        if asset_coll.CGMP_Collection_Manager.Is_Asset_Collection is False or asset_coll.CGMP_Collection_Manager.Is_Deployed is True:
            return False
        return True

    def execute(self, context):  
        asset_coll = context.collection
        uv_list = get_names_from_string(asset_coll.CGMP_Collection_Manager.Standard_UVs)
        if not uv_list:
            return False
        low_coll = asset_coll.CGMP_Collection_Manager.Lowpoly_Collection
        if low_coll:
            asset_objs = [obj for obj in low_coll.all_objects if obj.type == "MESH"]
        else:
            asset_objs = [obj for obj in asset_coll.all_objects if obj.type == "MESH"]
        for obj in asset_objs:
            set_standard_uvs(obj, uv_list)
        return {'FINISHED'}

    
######### morph
class CGMP_OT_Create_Proxy_Morph(bpy.types.Operator):
    bl_idname = "object.create_proxy_morph"
    bl_label = "Create Proxy Morph"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        return context.object.CGMP_Asset_Manager.Is_Real_Mesh 

    def execute(self, context):  
        # collect modifier settings
        proxy = context.object
        cgmp_mod_index = []
        cgmp_mod_index.append(proxy.modifiers.find(CGMP_GNODE_MODIFIER))
        cgmp_mod_index.append(proxy.modifiers.find(CGMP_VIRTUAL_UVS_MODIFIER))
        cgmp_mod_index.append(proxy.modifiers.find(CGMP_MATERIAL_OVERRIDE_MODIFIER))
        active_mods = []
        ## deactivate non gnode mods
        for index,mod in enumerate(proxy.modifiers):
            if mod.show_viewport is True:
                if index not in cgmp_mod_index:
                    active_mods.append(index)
                    mod.show_viewport = False
        # create morph object data
        ## activate gnode mods if morph is active
        if proxy.CGMP_Asset_Manager.Is_Morph is True:
            for index, mod in enumerate(proxy.modifiers):
                if index in cgmp_mod_index:
                    mod.show_viewport = True
        ## add uv warp modifiers
        warp_uvs = [item for item in proxy.CGMP_Asset_UVs if item.UV_Scale != 1.0 and item.Asset_UVs_List != "IGNORE"]
        for item in warp_uvs:
            warp_mod = item.Asset.modifiers.new("CGMP_UVWARP", "UV_WARP")
            warp_mod.uv_layer = item.Asset_UVs_List
            warp_mod.scale = (item.UV_Scale, item.UV_Scale)
        ## create data
        depsgraph = context.evaluated_depsgraph_get()
        eval_proxy = proxy.evaluated_get(depsgraph)
        eval_data = eval_proxy.data.copy()
        eval_data.update()
        proxy.CGMP_Asset_Manager.Proxy_Morph_Data = eval_data
        proxy.data = eval_data
        proxy.data.use_auto_smooth = True
        proxy.data.auto_smooth_angle = 3.1415927410125732
        ## remove warp modifiers
        for item in warp_uvs:
            warp_mod = item.Asset.modifiers.get("CGMP_UVWARP")
            item.Asset.modifiers.remove(warp_mod)
        ## reset state of modifiers 
        for index,mod in enumerate(proxy.modifiers):
            if index in active_mods:
                mod.show_viewport = True
            if proxy.CGMP_Asset_Manager.Is_Morph is True:
                if index in cgmp_mod_index:
                    mod.show_viewport = False
        # remove duplicate UV maps #TODO force removal of "UVMap" if all ignore or scale of 0
        virtual_uvs = set()
        for item in context.object.CGMP_Asset_UVs:
            virtual_uvs.add(item.Virtual_UV_Name)          
        for uv_map in reversed(context.object.data.uv_layers):
            if uv_map.name not in virtual_uvs:
                context.object.data.uv_layers.remove(uv_map)
        return {'FINISHED'}


class CGMP_OT_Switch_Proxy_Morph(bpy.types.Operator):
    bl_idname = "object.switch_proxy_morph"
    bl_label = "Switch Proxy Morph"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if context.object.CGMP_Asset_Manager.Proxy_Morph_Data is None:
            return False
        return True

    def execute(self, context):  
        proxy = context.object
        gnode_mod = proxy.modifiers.get(CGMP_GNODE_MODIFIER)
        virtual_uvs_mod = proxy.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
        mat_override_mod = proxy.modifiers.get(CGMP_MATERIAL_OVERRIDE_MODIFIER)

        if proxy.CGMP_Asset_Manager.Is_Morph is False:
            proxy.CGMP_Asset_Manager.Is_Morph = True

            gnode_mod.show_render = False
            gnode_mod.show_viewport = False

            if virtual_uvs_mod:
                virtual_uvs_mod.show_render = False
                virtual_uvs_mod.show_viewport = False

            if mat_override_mod:
                mat_override_mod.show_render = False
                mat_override_mod.show_viewport = False
        else:
            proxy.CGMP_Asset_Manager.Is_Morph = False

            gnode_mod.show_render = True
            gnode_mod.show_viewport = True

            if virtual_uvs_mod:
                virtual_uvs_mod.show_render = True
                virtual_uvs_mod.show_viewport = True

            if mat_override_mod:
                mat_override_mod.show_render = True
                mat_override_mod.show_viewport = True

        return {'FINISHED'}


########### material override
def update_material_overrides(scene):
    objects = []
    for vl in scene.view_layers:
        for obj in vl.objects:
            if obj.CGMP_Asset_Manager.Is_Proxy is True:
                objects.append(obj)
    for proxy in objects:
        assets = get_mesh_assets_from_proxy(proxy)
        asset_materials = set()
        for obj in assets:
            for slot in obj.material_slots:
                asset_materials.add(slot.material)
        override_materials = set()
        if proxy.CGMP_Asset_Material_Overrides:
            for override_slot in proxy.CGMP_Asset_Material_Overrides: # use obj.material_slots instead of data.materials -> considers object linked materials
                override_materials.add(override_slot.Asset_Material)
        if override_materials == asset_materials:
            continue
        remove_set = override_materials - asset_materials
        add_set = asset_materials - override_materials
        # print(len(proxy.CGMP_Asset_Material_Overrides))
        # print("asset_mats", asset_materials)
        # print("override_mats", override_materials)
        # print("remove", remove_set)
        # print("add", add_set)
        ## remove deprecated
        if proxy.CGMP_Asset_Material_Overrides:
            for mat in remove_set:
                length = len(proxy.CGMP_Asset_Material_Overrides) - 1
                for index, override_slot in enumerate(reversed(proxy.CGMP_Asset_Material_Overrides)):
                    if override_slot.Asset_Material == mat:
                        proxy.CGMP_Asset_Material_Overrides.remove(length - index)  
        ## add new materials
        for mat in add_set:
            override_slot = proxy.CGMP_Asset_Material_Overrides.add()
            override_slot.Asset_Material = mat
        if len(remove_set) != 0 or len(add_set) != 0:
            update_mat_override_node_group(proxy)

def update_mat_override_node_group(proxy):
    override_mod = proxy.modifiers.get(CGMP_MATERIAL_OVERRIDE_MODIFIER)
    override_node_group = None
    if not override_mod:
        override_mod = proxy.modifiers.new(CGMP_MATERIAL_OVERRIDE_MODIFIER, "NODES")
        if proxy.CGMP_Asset_Manager.Is_Morph is True:
            override_mod.show_viewport = False
            override_mod.show_render = False
        override_node_group = bpy.data.node_groups.new("MAT_OVERRIDE_" + proxy.name, type= "GeometryNodeTree")
        override_mod.node_group = override_node_group
        override_node_group.inputs.new("NodeSocketGeometry", "Input")
        override_node_group.outputs.new("NodeSocketGeometry", "Ouput")
        create_geometry_node(override_node_group, "NodeGroupInput", "Mat Override Input", "Mat Override Input", (0,0))
        output = create_geometry_node(override_node_group, "NodeGroupOutput", "Mat Override Output", "Mat Override Output", (1000,0))
        join_node = create_geometry_node(override_node_group, "GeometryNodeJoinGeometry", "Join Geometry", "Join Geometry", (800,0))
        override_node_group.links.new(output.inputs[0], join_node.outputs[0])
        
    else:
        override_node_group = override_mod.node_group
    ## remove nodes
    for node in reversed(override_node_group.nodes):
        if node.type == 'REPLACE_MATERIAL':
            override_node_group.nodes.remove(node)
        elif node.type == 'SEPARATE_GEOMETRY':
            override_node_group.nodes.remove(node)
        elif node.type == 'MATERIAL_SELECTION':
            override_node_group.nodes.remove(node)
        elif node.type == 'DELETE_GEOMETRY':
            override_node_group.nodes.remove(node)
            
        ## add nodes
    if proxy.CGMP_Asset_Material_Overrides:
        input = override_node_group.nodes["Mat Override Input"]
        output = override_node_group.nodes["Mat Override Output"]
        join_node = override_node_group.nodes["Join Geometry"]
        prev_delete_node = None
        offset_multiplier = 0
        for override_slot in proxy.CGMP_Asset_Material_Overrides:
            if not override_slot.Override_Material:
                continue
            selection_node = create_geometry_node(override_node_group, "GeometryNodeMaterialSelection", "Mat Selection", "Mat Selection", (200,-200*offset_multiplier))
            separation_node = create_geometry_node(override_node_group, "GeometryNodeSeparateGeometry", "Separate Geo", "Separate Geo", (400,-200*offset_multiplier))
            separation_node.domain = "INSTANCE"
            replace_node = create_geometry_node(override_node_group, "GeometryNodeReplaceMaterial", "Replace Mat", "Replace Mat", (600,-200*offset_multiplier))
            delete_node = create_geometry_node(override_node_group, "GeometryNodeDeleteGeometry", "Delete Geo", "Delete Geo", (200*offset_multiplier,200))
            delete_node.domain = "INSTANCE"
            offset_multiplier += 1
            selection_node.inputs[0].default_value = override_slot.Asset_Material
            replace_node.inputs[1].default_value = override_slot.Asset_Material
            replace_node.inputs[2].default_value = override_slot.Override_Material
            override_node_group.links.new(replace_node.inputs[0], separation_node.outputs[0])
            override_node_group.links.new(separation_node.inputs[1], selection_node.outputs[0])
            override_node_group.links.new(separation_node.inputs[0], input.outputs[0])
            override_node_group.links.new(join_node.inputs[0], replace_node.outputs[0])
            override_node_group.links.new(delete_node.inputs[1], selection_node.outputs[0])
            if prev_delete_node:
                override_node_group.links.new(delete_node.inputs[0], prev_delete_node.outputs[0])
            else:
                override_node_group.links.new(delete_node.inputs[0], input.outputs[0])
            prev_delete_node = delete_node
                
        if offset_multiplier != 0:
            override_node_group.links.new(output.inputs[0], join_node.outputs[0])
            override_node_group.links.new(join_node.inputs[0], delete_node.outputs[0])
        else:
            override_node_group.links.new(output.inputs[0], input.outputs[0])
            
    sort_modifier_stack(proxy)

class CGMP_OT_Manipulate_Material_Overrides(bpy.types.Operator):
    bl_idname = "object.cgmp_manipulate_material_overrides"
    bl_label = "Manipulate Material Overrides"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        obj = context.object
        if not obj:
            return False
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        obj = context.object
        if obj.CGMP_Asset_Material_Overrides:
            for override_slot in obj.CGMP_Asset_Material_Overrides:
                if override_slot.Asset_Material:
                    row = box.row()
                    row.label(text = override_slot.Asset_Material.name, icon= "MATERIAL")
                    row.prop(override_slot, "Override_Material", text = "")
    
    def execute(self, context):  
        return {'FINISHED'}
    
########### virtual uvs
def update_repack_toggle_slots(proxy, remove_uvs, add_uvs, rename_tuple : tuple):
    if rename_tuple:
        print("rename")
        for item in proxy.CGMP_Asset_VirtUal_UVs_Repack:
            if item.name == rename_tuple[0]:
                item.name = rename_tuple[1]
                break
        return
    index = len(proxy.CGMP_Asset_VirtUal_UVs_Repack)
    for i, item in enumerate(reversed(proxy.CGMP_Asset_VirtUal_UVs_Repack), start=1):
        if item.name in remove_uvs:
            proxy.CGMP_Asset_VirtUal_UVs_Repack.remove(index-i)
    for uv_name in add_uvs:
        print("test")
        item = proxy.CGMP_Asset_VirtUal_UVs_Repack.add()
        item.name = uv_name

def update_virtual_uvs_slots(scene):
    objects = []
    for vl in scene.view_layers:
        a_obj = vl.objects.active
        if a_obj:
            if a_obj.CGMP_Asset_Manager.Is_Proxy is True:
                objects.append(vl.objects.active)
    for proxy in objects:
        proxy_uvs = set(uv.name for uv in proxy.data.uv_layers)
        slotted_virtual_uvs = set(slot.Virtual_UV_Name for slot in proxy.CGMP_Asset_UVs)
        remove_uvs = slotted_virtual_uvs - proxy_uvs
        add_uvs = proxy_uvs - slotted_virtual_uvs
        slotted_virtual_uvs -= remove_uvs # update the list. exclude add set because new assets need to be added first to the existing virtual uvs
        # handle uv map renames
        if len(remove_uvs) == 1 and proxy.CGMP_Asset_Manager.UV_Map_Count == len(proxy.data.uv_layers):
            remove_name = remove_uvs.pop()
            add_name = add_uvs.pop()
            update_repack_toggle_slots(proxy,None,None, (remove_name,add_name))
            for slot in proxy.CGMP_Asset_UVs:
                if slot.Virtual_UV_Name == remove_name:
                    slot.name = add_name + slot.name[len(remove_name):]
                    slot.Virtual_UV_Name = add_name
            build_virtual_uvs_gNode(proxy)
        if proxy.CGMP_Asset_Manager.UV_Map_Count != len(proxy.data.uv_layers):
            proxy.CGMP_Asset_Manager.UV_Map_Count = len(proxy.data.uv_layers)
        update_repack_toggle_slots(proxy,remove_uvs, add_uvs, None )
        # remove slots containing old virtual uvs
        index = len(proxy.CGMP_Asset_UVs) - 1
        for i, slot in enumerate(reversed(proxy.CGMP_Asset_UVs)):
            if slot.Virtual_UV_Name in remove_uvs:
                proxy.CGMP_Asset_UVs.remove(index-i)
        # update asset objects 
        assets = get_mesh_assets_from_proxy(proxy)
        asset_names = set(obj.name for obj in assets)
        slotted_assets_names = set(slot.Asset.name for slot in proxy.CGMP_Asset_UVs if slot.Asset is not None)
        remove_asset_names = slotted_assets_names - asset_names
        add_asset_names = asset_names - slotted_assets_names
        
        ## remove slots containing the obsolete asset
        index = len(proxy.CGMP_Asset_UVs) - 1
        for i, slot in enumerate(reversed(proxy.CGMP_Asset_UVs)):
            if slot.Asset is None: # if asset got force deleted
                proxy.CGMP_Asset_UVs.remove(index - i)
            elif slot.Asset.name in remove_asset_names:
                proxy.CGMP_Asset_UVs.remove(index - i)
        ## add slots with new assets          
        for virtual_uv_name in slotted_virtual_uvs:
            for asset_name in add_asset_names:
                slot = proxy.CGMP_Asset_UVs.add()
                slot.name = f"{virtual_uv_name}_{asset_name}"
                slot.Virtual_UV_Name = virtual_uv_name
                slot.Asset = bpy.data.objects.get(asset_name)
        ## add new slots for new virtual uvs. new_virtual_uvs X slotted_assets
        slotted_assets_names -= remove_asset_names # update the list
        slotted_assets_names |= add_asset_names # also include since complete list needed for new virtual uvs
        for virtual_uv_name in add_uvs:
            for asset_name in slotted_assets_names:
                slot = proxy.CGMP_Asset_UVs.add()
                slot.name = f"{virtual_uv_name}_{asset_name}"
                slot.Virtual_UV_Name = virtual_uv_name
                slot.Asset = bpy.data.objects.get(asset_name)
        # update renamed objects
        for slot in proxy.CGMP_Asset_UVs:
            if slot.name.endswith(slot.Asset.name) is False:
                slot.name = slot.name[:len(slot.Virtual_UV_Name)+1]
                slot.name += slot.Asset.name
        # GPT - sort the entire property collection by name
        ## Create a sorted list of the names
        sorted_names = sorted([item.name for item in proxy.CGMP_Asset_UVs])
        ## Sort the collection using move()
        for i, sorted_name in enumerate(sorted_names):
            if proxy.CGMP_Asset_UVs[i].name != sorted_name:
                for j, item in enumerate(proxy.CGMP_Asset_UVs[i:], start=i):
                    if item.name == sorted_name:
                        proxy.CGMP_Asset_UVs.move(j, i)
                        break
        if remove_uvs or add_uvs or remove_asset_names or add_asset_names:
            build_virtual_uvs_gNode(proxy)
                
def build_virtual_uvs_gNode(proxy:bpy.types.Object):
    # geometry note update
    ## create modifier and node group if not existent
    virtual_uv_mod = proxy.modifiers.get(CGMP_VIRTUAL_UVS_MODIFIER)
    if not virtual_uv_mod:
        virtual_uv_mod = proxy.modifiers.new(name=CGMP_VIRTUAL_UVS_MODIFIER, type="NODES")
        if proxy.CGMP_Asset_Manager.Is_Morph is True:
            virtual_uv_mod.show_viewport = False
            virtual_uv_mod.show_render = False
        gnode_group = bpy.data.node_groups.new(name=f"{proxy.name}_VUVS", type= "GeometryNodeTree")
        virtual_uv_mod.node_group = gnode_group
        gnode_group.inputs.new("NodeSocketGeometry", "Input")
        gnode_group.outputs.new("NodeSocketGeometry", "Ouput")
        sort_modifier_stack(proxy)
    
    gnode_group = virtual_uv_mod.node_group
    ## remove old nodes
    gnode_group.nodes.clear()

    ## add nodes
    uv_maps = set()
    masks = set()
    virtual_uvs = set()
    uv_asset_mapping_dict = {}
    for item in proxy.CGMP_Asset_UVs:
        if item.Asset_UVs_List == "IGNORE":
            continue
        masks.add(f"{ASSET_ID_ATTR}{item.Asset.name}")
        uv_maps.add(item.Asset_UVs_List)
        virtual_uvs.add(item.Virtual_UV_Name)
        virt_uv_dict = uv_asset_mapping_dict.get(item.Virtual_UV_Name)
        if not virt_uv_dict:
            virt_uv_dict = {}
            uv_asset_mapping_dict[item.Virtual_UV_Name] = virt_uv_dict
        mapped_assets = virt_uv_dict.get(item.Asset_UVs_List)
        if not mapped_assets:
            mapped_assets = set()
            virt_uv_dict[item.Asset_UVs_List] = mapped_assets
        mapped_assets.add(item.Asset.name)  
    input_node =  create_geometry_node(gnode_group, "NodeGroupInput", "gNode Input", "gNode Input", (0, 0))
    ouput_node =  create_geometry_node(gnode_group, "NodeGroupOutput", "gNode Ouptut", "gNode Ouptut", (1000, 0))
    if not virtual_uvs or proxy.CGMP_Asset_Manager.Is_Real_Mesh is False:
        gnode_group.links.new(ouput_node.inputs[0], input_node.outputs[0])
        return 
    ### uvs_attr  
    for bool_node_index, uv_name in enumerate(uv_maps, start=1):
        uv_attribute_node = create_geometry_node(gnode_group, "GeometryNodeInputNamedAttribute",uv_name, uv_name,(0, 200 * bool_node_index))
        uv_attribute_node.data_type = "FLOAT_VECTOR"
        uv_attribute_node.inputs[0].default_value = uv_name
    ### mask_attr  
    for bool_node_index, asset_id_name in enumerate(masks, start=1):
        mask_attribute_node = create_geometry_node(gnode_group, "GeometryNodeInputNamedAttribute",asset_id_name, asset_id_name,(0, - 200 * bool_node_index))
        mask_attribute_node.data_type = "BOOLEAN"
        mask_attribute_node.inputs[0].default_value = asset_id_name
    ### store_attr & repack & repack bool
    prev_store_node = None
    for bool_node_index, virtual_uv_name in enumerate(virtual_uvs):
        store_node = create_geometry_node(gnode_group, "GeometryNodeStoreNamedAttribute",f"VIRTUAL_{virtual_uv_name}", f"VIRTUAL_{virtual_uv_name}",(800, bool_node_index*-300))
        store_node.inputs[2].default_value = virtual_uv_name
        store_node.domain = "CORNER"
        store_node.data_type = "FLOAT2"
        if bool_node_index == 0:
            gnode_group.links.new(store_node.inputs[0], input_node.outputs[0])
        pack_node  = create_geometry_node(gnode_group, "GeometryNodeUVPackIslands",f"{virtual_uv_name}_Pack", f"{virtual_uv_name}_Pack",(600, 200 + 200 * bool_node_index))
        #### set state according to repack toggle
        pack_node.mute = not proxy.CGMP_Asset_VirtUal_UVs_Repack.get(virtual_uv_name).Repack_UVs
        gnode_group.links.new(store_node.inputs[3], pack_node.outputs[0])
        if prev_store_node is not None:
            gnode_group.links.new(store_node.inputs[0], prev_store_node.outputs[0])
        prev_store_node = store_node
    gnode_group.links.new(ouput_node.inputs[0], prev_store_node.outputs[0])
        
    ## create the masked uvs
    mul_node_index = 1
    for virtual_uv_name in virtual_uvs:
        virt_uv_dict = uv_asset_mapping_dict.get(virtual_uv_name)
        prev_masked_uv = None
        for uv_name, mapped_assets in virt_uv_dict.items():
            # print(f"virtual_uv_name: {virtual_uv_name}, uv_map: {uv_name}, mapped_assets: {mapped_assets}")
            ### combine masks attr
            prev_mask = None
            bool_node_index = 1
            for mask in mapped_assets:
                if not prev_mask:
                    prev_mask = gnode_group.nodes.get(f"{ASSET_ID_ATTR}{mask}") #taken from populatin of masks set
                    continue
                bool_node_mask = create_geometry_node(gnode_group,"FunctionNodeBooleanMath", f"{prev_mask.name}_{mask}_OR",f"{prev_mask.name}_{mask}_OR", (200,-200*bool_node_index))
                bool_node_mask.operation = "OR"
                mask_attr = gnode_group.nodes.get(f"{ASSET_ID_ATTR}{mask}")
                if prev_mask.type == "INPUT_ATTRIBUTE": # attr_node output index depends on type selected. boolean is [3]
                    gnode_group.links.new(bool_node_mask.inputs[0], prev_mask.outputs[3]) # in the first step prev_mask is a mask node. then it is a boolean node
                else:
                    gnode_group.links.new(bool_node_mask.inputs[0], prev_mask.outputs[0])
                gnode_group.links.new(bool_node_mask.inputs[1], mask_attr.outputs[3])
                prev_mask = bool_node_mask
                bool_node_index += 1
            ### combine final mask with uv_attr
            if prev_mask is None:
                continue
            multiply_mask = create_geometry_node(gnode_group,"ShaderNodeVectorMath", "Multiply", "Multiply", (200,200*mul_node_index))
            multiply_mask.operation = "MULTIPLY"
            uv_attr = gnode_group.nodes.get(uv_name)
            gnode_group.links.new(multiply_mask.inputs[0], uv_attr.outputs[0]) # attr_node output index depends on type selected. vector is [0]
            if prev_mask.type == "INPUT_ATTRIBUTE": # attr_node output index depends on type selected
                gnode_group.links.new(multiply_mask.inputs[1], prev_mask.outputs[3]) # in case mask directly used on uv attr
            else:
                gnode_group.links.new(multiply_mask.inputs[1], prev_mask.outputs[0])
            ### combine the now masked uv attr together 
            mul_node_index += 1
            if prev_masked_uv is None:
                prev_masked_uv = multiply_mask
                continue
            add_masked_uvs = create_geometry_node(gnode_group,"ShaderNodeVectorMath", "Add", "Add", (400,200*(mul_node_index-1)))
            add_masked_uvs.operation = "ADD"
            gnode_group.links.new(add_masked_uvs.inputs[0], prev_masked_uv.outputs[0])
            gnode_group.links.new(add_masked_uvs.inputs[1], multiply_mask.outputs[0])
            prev_masked_uv = add_masked_uvs
        ### connect final masked uv atte to pack node
        pack_node = gnode_group.nodes.get(f"{virtual_uv_name}_Pack")
        gnode_group.links.new(pack_node.inputs[0],prev_masked_uv.outputs[0])
    # set uv pack node state


class CGMP_OT_Manipulate_Virtual_UVs(bpy.types.Operator):
    bl_idname = "object.cgmp_manipulate_virtual_uvs"
    bl_label = "Manipulate Virtual UVs"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        obj = context.object
        if not obj:
            return False
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        obj = context.object
        prev_virt_uv = None
        for slot in obj.CGMP_Asset_UVs:
            if prev_virt_uv is None:
                prev_virt_uv = slot.Virtual_UV_Name
            if slot.Virtual_UV_Name != prev_virt_uv:
                row = box.row()
                row.prop(data = obj.CGMP_Asset_VirtUal_UVs_Repack.get(prev_virt_uv), property="Repack_UVs", icon="UV_VERTEXSEL")
            row = box.row(align=True)
            row.label(text = slot.name)
            row.scale_x = 0.5
            row.prop(data = slot, property="Asset_UVs_List", text="")
            row.prop(data = slot, property="UV_Scale", text="", slider=True)
            prev_virt_uv = slot.Virtual_UV_Name
        if prev_virt_uv:
            row = box.row()
            row.prop(data = obj.CGMP_Asset_VirtUal_UVs_Repack.get(prev_virt_uv), property="Repack_UVs", icon="UV_VERTEXSEL")
    
    def execute(self, context):  
    
        return {'FINISHED'}

############ export
def create_slice_gnode_group(proxy_id_chain, asset_id):
    gnode_group = bpy.data.node_groups.new(name="GSLICE", type= "GeometryNodeTree")
    gnode_group.inputs.new("NodeSocketGeometry", "Input")
    gnode_group.outputs.new("NodeSocketGeometry", "Ouput")
    input_node =  create_geometry_node(gnode_group, "NodeGroupInput", "gNode Input", "gNode Input", (0, 0))
    output_node =  create_geometry_node(gnode_group, "NodeGroupOutput", "gNode Ouptut", "gNode Ouptut", (500, 0))
    separate_node =  create_geometry_node(gnode_group, "GeometryNodeSeparateGeometry", "Separate Geo", "Separate Geo", (200, 0))
    gnode_group.links.new(separate_node.inputs[0], input_node.outputs[0])
    gnode_group.links.new(output_node.inputs[0], separate_node.outputs[0])
    
    prev_proxy_id_attr_node = None
    prev_proxy_id_bool_node = None
    for index, proxy_id in enumerate(proxy_id_chain, start=3):
        proxy_id_attr_node = create_geometry_node(gnode_group, "GeometryNodeInputNamedAttribute",proxy_id, proxy_id,(-500, - 40 * index))
        proxy_id_attr_node.data_type = "BOOLEAN"
        proxy_id_attr_node.inputs[0].default_value = proxy_id
        proxy_id_attr_node.width = 250
        proxy_id_attr_node.hide = True

        if prev_proxy_id_attr_node:
            proxy_id_bool_node = create_geometry_node(gnode_group, "FunctionNodeBooleanMath", "Proxy ID Bool", "Proxy ID Bool", (-150 ,-40*index))
            proxy_id_bool_node.hide = True
            if prev_proxy_id_bool_node: 
                gnode_group.links.new(proxy_id_bool_node.inputs[0], prev_proxy_id_bool_node.outputs[0])
                gnode_group.links.new(proxy_id_bool_node.inputs[1], proxy_id_attr_node.outputs[3])
            else:
                gnode_group.links.new(proxy_id_bool_node.inputs[0], prev_proxy_id_attr_node.outputs[3])
                gnode_group.links.new(proxy_id_bool_node.inputs[1], proxy_id_attr_node.outputs[3])        
            prev_proxy_id_bool_node = proxy_id_bool_node
        prev_proxy_id_attr_node = proxy_id_attr_node

    asset_id_attr_node = create_geometry_node(gnode_group, "GeometryNodeInputNamedAttribute",asset_id, asset_id,(-500, - 40 * (index + 2)))
    asset_id_attr_node.data_type = "BOOLEAN"
    asset_id_attr_node.inputs[0].default_value = asset_id
    asset_id_attr_node.width = 250
    asset_id_attr_node.hide = True

    proxy_asset_bool_node = create_geometry_node(gnode_group, "FunctionNodeBooleanMath","Proxy To Asset Bool","Proxy To Asset Bool", (0, -100))
    proxy_asset_bool_node.hide = True
    if prev_proxy_id_bool_node:
        gnode_group.links.new(proxy_asset_bool_node.inputs[0], prev_proxy_id_bool_node.outputs[0])        
        gnode_group.links.new(proxy_asset_bool_node.inputs[1], asset_id_attr_node.outputs[3])      
    else:  
        gnode_group.links.new(proxy_asset_bool_node.inputs[0], prev_proxy_id_attr_node.outputs[3])        
        gnode_group.links.new(proxy_asset_bool_node.inputs[1], asset_id_attr_node.outputs[3])      
    gnode_group.links.new(separate_node.inputs[1], proxy_asset_bool_node.outputs[0])
    return gnode_group

def get_chained_proxy_asset_ids(proxy):
    def recursive(proxy, chain_list, proxy_id_chain):
        asset_coll = proxy.CGMP_Asset_Manager.Asset_Collection
        proxy_assets_ids = [ f"{ASSET_ID_ATTR}{obj.name}" for obj in asset_coll.all_objects if obj.type == "MESH" and obj.CGMP_Asset_Manager.Is_Proxy is False]  
        if proxy_assets_ids:
            chain_list.append((proxy_id_chain, proxy_assets_ids))
        sub_proxies = [obj for obj in asset_coll.all_objects if obj.CGMP_Asset_Manager.Is_Proxy is True]
        for sub_proxy in sub_proxies:
            sub_proxy_id_chain = proxy_id_chain.copy()
            sub_proxy_id_chain.append(f"{PROXY_ID_ATTR}{sub_proxy.name}")
            recursive(sub_proxy, chain_list, sub_proxy_id_chain)
            
    chain_list = []
    proxy_id_chain = [f"{PROXY_ID_ATTR}{proxy.name}"]
    recursive(proxy, chain_list, proxy_id_chain)
    return chain_list

class CGMP_OT_Spawn_Proxy_Assets(bpy.types.Operator):
    bl_idname = "object.cgmp_spawn_proxy_assets"
    bl_label = "Spawn assets from Proxy"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        obj = context.object
        if not obj:
            return False
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        if obj.CGMP_Asset_Manager.Is_Morph is False:
            return False
        for coll in bpy.data.collections:
            if coll.CGMP_Collection_Manager.Is_Deployed is True:
                return False
        return True

    def execute(self, context):  
        proxy = context.object
        proxy.select_set(False)
        proxy_attr_list = [attr.name for attr in  proxy.data.attributes] #must be handled this way since it seems impossible to access evaluated geometry node data 
        chain_list = get_chained_proxy_asset_ids(proxy)
        for chain in chain_list:
            for asset_id in chain[1]:
                if asset_id not in proxy_attr_list:
                    continue
                export_data = proxy.CGMP_Asset_Manager.Proxy_Morph_Data.copy()
                export_asset = bpy.data.objects.new(name=f"CGMP_PROXY_MORPH_{asset_id}", object_data=export_data)
                # calculate the origin world transform for each export asset
                prev_chain_world_mat = None
                for proxy_id in chain[0]:
                    chain_proxy = bpy.data.objects.get(proxy_id.replace(PROXY_ID_ATTR, ""))
                    if prev_chain_world_mat:
                        prev_chain_world_mat @= chain_proxy.matrix_world.copy() 
                    else:
                        prev_chain_world_mat = chain_proxy.matrix_world.copy()
                asset = bpy.data.objects.get(asset_id.replace(ASSET_ID_ATTR, ""))
                prev_chain_world_mat @= asset.matrix_world.copy()
                ## remove shear component from matrix so the shear isn´t removed when converting the vertex space to export_asset origin
                loc, rot, scale = prev_chain_world_mat.decompose()
                prev_chain_world_mat = mathutils.Matrix.Translation(loc) @ rot.to_matrix().to_4x4() @ (mathutils.Matrix.Scale(scale[0], 4, (1, 0, 0)) @ mathutils.Matrix.Scale(scale[1], 4, (0, 1, 0)) @ mathutils.Matrix.Scale(scale[2], 4, (0, 0, 1)))
                export_asset.matrix_world = prev_chain_world_mat.copy()
                # translate export vertices to right position 
                for vertex in export_data.vertices:
                    vertex.co = (proxy.matrix_world.inverted() @ prev_chain_world_mat).inverted() @ vertex.co
                export_data.update()
                # export_asset.matrix_world = proxy.matrix_world.copy()
                sMod = export_asset.modifiers.new(name="CGMP_SLICE", type="NODES")
                snode_group = create_slice_gnode_group(chain[0], asset_id)
                sMod.node_group = snode_group
                context.collection.objects.link(export_asset)
                export_asset.select_set(True)
        return {'FINISHED'}

        
class CGMP_OT_Spawn_Proxy_Assets_Raw(bpy.types.Operator):
    bl_idname = "object.cgmp_spawn_proxy_assets_raw"
    bl_label = "Raw Spawn assets from Proxy"
    bl_options = {'REGISTER', 'UNDO'}

    mode : bpy.props.IntProperty(default=0)
    column_length : bpy.props.IntProperty(default = 5, min=1, soft_max=20)
    offset : bpy.props.FloatProperty(default=0.5, min = 0, soft_max=5)

    @classmethod    
    def poll(self, context: bpy.types.Context):
        obj = context.object
        if not obj:
            return False
        if obj.CGMP_Asset_Manager.Is_Proxy is False:
            return False
        if obj.CGMP_Asset_Manager.Is_Morph is False:
            return False
        for coll in bpy.data.collections:
            if coll.CGMP_Collection_Manager.Is_Deployed is True:
                return False
        return True


    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        row = layout.row()
        row.prop(self, "column_length")
        row.prop(self, "offset")
    
    def execute(self, context):  
        proxy = context.object
        proxy.select_set(False)
        if self.mode == 0: #TODO create version which detects all unique assets 
            assets = [bpy.data.objects[attr.name.replace(ASSET_ID_ATTR, "")] for attr in proxy.data.attributes if attr.name.startswith(ASSET_ID_ATTR)] 
        bb_size = [0,0]
        for obj in assets:
            if obj.dimensions[0] > bb_size[0]:
                bb_size[0] = obj.dimensions[0]
            if obj.dimensions[1] > bb_size[1]:
                bb_size[1] = obj.dimensions[1]

        for index, obj in enumerate(assets):
            export_asset = bpy.data.objects.new(name=f"EXPORT_{obj.name}", object_data = obj.data.copy())
            export_asset.location[0] = (index % self.column_length) * (bb_size[0] + self.offset)
            export_asset.location[1] = (index // self.column_length) * (bb_size[1] + self.offset)
            context.collection.objects.link(export_asset)
            export_asset.select_set(True)
            
        return {'FINISHED'}


#######  other
class CGMP_OT_Monitor_Deployed_Color(bpy.types.Operator): # NOTE deprecated. now in handler. original code not working when using undo. inefficient method used
    bl_idname = "object.cgmp_monitor_deployed_color"
    bl_label = "Monitor Color of Deployed Assets"
    bl_options = {'REGISTER', 'UNDO'}
    

    _timer = None
    _undo_steps = 32
    objects_in_collection = set()
    count = 1

    def modal(self, context, event):
        if event.type == 'TIMER':
            context.preferences.edit.undo_steps = 0
            # # find proper collections and objects
            # deployed_colls = [coll for coll in bpy.data.collections if coll.CGMP_Collection_Manager.Is_Deployed is True]
            # if not deployed_colls:
            #     context.preferences.edit.undo_steps = self._undo_steps
            #     context.window_manager.event_timer_remove(self._timer)
            #     for coll in bpy.data.collections:
            #         if coll.CGMP_Collection_Manager.Is_Asset_Collection:
            #             for obj in coll.all_objects:
            #                 obj.color = coll.CGMP_Collection_Manager.AssetColor
            #     return {'FINISHED'}
            # current_objects = set()
            # for coll in deployed_colls:
            #     for obj in coll.all_objects:
            #         current_objects.add(obj)
            # added_objects = current_objects - self.objects_in_collection
            # removed_objects = self.objects_in_collection - current_objects

            # # Set color to asset color for added objects
            # for obj in added_objects:
            #     if obj.CGMP_Asset_Manager.Is_Proxy is True:
            #         for coll in obj.users_collection:
            #             if coll == obj.CGMP_Asset_Manager.Asset_Collection:
            #                 coll.objects.unlink(obj)
            #                 cgmp.message(f"Object {obj.name} has been unlinked", "Cyclic dependency", "ERROR")
            #     coll =  obj.users_collection[0]            
            #     try:
            #         obj.color = coll.CGMP_Collection_Manager.AssetColor
            #     except:
            #         pass
            # # Set color to white for removed objects
            # for obj in removed_objects:
            #     try:
            #         if obj.CGMP_Asset_Manager.Is_Proxy is True:
            #             obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.ProxyColor
            #         else:
            #             obj.color = (1,1,1,1)  # White
            #     except:
            #         pass
            # self.objects_in_collection = current_objects
       ##################################################################################################
            # do a general check to fix errors when using undo / redo
            # basically same functionallity but less performant
            self.count += 1
            if self.count % 2 == 0:
                self.count = 1
                # find proper collections
                all_objects = set(context.scene.collection.all_objects)
                deployed_colls = [coll for coll in context.scene.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Deployed is True]
                deployed_assets = set()
                for coll in deployed_colls:
                    for obj in coll.all_objects:
                        deployed_assets.add(obj)
                non_deployed_objects = all_objects - deployed_assets
                # handle cyclic dependency
                # Set color to asset color for added objects
                for coll in deployed_colls:
                    coll_color = coll.CGMP_Collection_Manager.AssetColor
                    for obj in coll.all_objects:
                        if obj.CGMP_Asset_Manager.Is_Proxy is True:
                            obj.color = coll.CGMP_Collection_Manager.SubProxyColor
                            for coll in obj.users_collection:
                                if coll == obj.CGMP_Asset_Manager.Asset_Collection:
                                    coll.objects.unlink(obj)
                                    cgmp.message(f"Object {obj.name} has been unlinked", "Cyclic dependency", "ERROR")
                        else:
                            try:
                                obj.color = coll_color
                            except: pass
                if non_deployed_objects is not None:
                    for obj in non_deployed_objects:
                        for coll in deployed_colls:
                            asset_col = coll.CGMP_Collection_Manager.AssetColor
                            # Set color to white for removed objects
                            if cgmp.is_identical_color(asset_col, obj.color, 0.1):
                                try:
                                    if obj.CGMP_Asset_Manager.Is_Proxy is True:
                                        obj.color = obj.CGMP_Asset_Manager.Asset_Collection.CGMP_Collection_Manager.ProxyColor
                                    else:
                                        obj.color = (1,1,1,1)
                                except: pass
                vault = bpy.data.scenes.get(CGMP_VAULT_SCENE)
                if vault:
                    vault_colls = set(coll for coll in vault.collection.children_recursive)
                    asset_colls = set(coll for coll in vault.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Asset_Collection)
                    colls = set(coll for coll in bpy.data.collections)
                    folder_colls = []
                    get_folder_colls(bpy.data.scenes[CGMP_VAULT_SCENE].collection, folder_colls)
                    folder_colls = set(folder_colls)
                    non_asset_colls = colls - vault_colls
                    child_asset_colls = vault_colls - folder_colls - asset_colls
                    for coll in non_asset_colls:
                        if coll.color_tag != "NONE":
                            coll.color_tag = "NONE"
                    for coll in asset_colls:
                        if coll.color_tag != "COLOR_06":
                            coll.color_tag = "COLOR_06"
                        if coll.CGMP_Collection_Manager.Is_Deployed:
                            coll.color_tag = "COLOR_01"
                    for coll in folder_colls:
                        if coll.color_tag != "COLOR_05":
                            coll.color_tag = "COLOR_05"
                    for coll in child_asset_colls:
                        if coll.color_tag != "COLOR_07":
                            coll.color_tag = "COLOR_07"
                            

            if not deployed_colls:
                context.preferences.edit.undo_steps = self._undo_steps
                context.window_manager.event_timer_remove(self._timer)
                for coll in bpy.data.collections:
                    if coll.CGMP_Collection_Manager.Is_Asset_Collection:
                        for obj in coll.all_objects:
                            obj.color = coll.CGMP_Collection_Manager.AssetColor
                return {'FINISHED'}
                            
            context.preferences.edit.undo_steps = self._undo_steps
        return {'PASS_THROUGH'}
    
    def cancel(self, context):
        context.window_manager.event_timer_remove(self._timer)

    def execute(self, context):
        self._timer = context.window_manager.event_timer_add(0.5, window=context.window)
        context.window_manager.modal_handler_add(self)
        self._undo_steps = context.preferences.edit.undo_steps
        return {'RUNNING_MODAL'}

    
class CGMP_OT_Test_Operator(bpy.types.Operator):
    bl_idname = "object.test_operator"
    bl_label = "Test"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def execute(self, context):  
      
        # active = context.object
        # active.select_set(False)
        # obj = context.selected_objects[0]
        # update_shadow_collection(context.collection)
        
    
        return {'FINISHED'}

# !SECTION ####################################################################################
# SECTION menus ###############################################################################

class CGMP_OT_Show_Proxy_Menu(bpy.types.Operator):
    bl_idname = "object.cgmp_show_proxy_menu"
    bl_label = "Proxy Menu"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        obj = context.active_object
        selObjs = context.selected_objects
        layout = self.layout
        scene = context.scene
        coll = context.collection
        scene = context.scene
        wm = context.window_manager

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        row.prop(data=wm.CGMP_Manager, property="display_shear",text="Display Shear", icon="ERROR", toggle=True)
        row = col.row(align=True)
        op = row.operator("object.cgmp_proxy_quality_mode", text="Performance")
        op.mode = 0
        op = row.operator("object.cgmp_proxy_quality_mode", text="Quality Mode")
        op.mode = 1
        row = col.row(align = True)
        row.operator("object.cgmp_proxy_undeploy_all")
        box.label(text = "Proxy")
    
        col = box.column(align=True)
        row = col.row(align = True)
        row.operator("object.cgmp_asset_construct", icon="ASSET_MANAGER", text="")
        row.prop(data=wm.CGMP_Manager, property="folder_coll", text="", icon="COLLECTION_COLOR_05")
        # row = col.row(align = True)
        row.operator("object.cgmp_create_proxy_from_asset", text = "", icon="GHOST_ENABLED")
        row.operator("object.cgmp_transmute_proxies", text="", icon="RNA")
        col.separator(factor = 1)

        
        box = layout.box()
        box.active = True if obj else False
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("object.cgmp_proxy_mode_set_global", text="", icon="RESTRICT_VIEW_OFF")
        if obj:
            row.prop(data=obj.CGMP_Asset_Manager, property="Proxy_Mode", text="", icon= "COLLECTION_COLOR_07")
        else:
            row.label(text = "No proxy selected")
        row = col.row(align=True)
        row.label(text="Recursive Mode")
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text="", icon='RADIOBUT_OFF')
        op.mode = "None" # must be set for some reason
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text="", icon='TRIA_RIGHT')
        op.mode = "Base_Collection"
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text= "", icon= 'TRIA_DOWN')
        op.mode = "Lowpoly_Collection"
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text = "", icon='TRIA_UP')
        op.mode = "Highpoly_Collection"        

        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("object.cgmp_reveal_assets", icon="HIDE_OFF", text = "")
        if obj:
            row.operator("object.cgmp_toggle_proxy_modifier", text = "", depress= obj.CGMP_Asset_Manager.Is_Real_Mesh, icon='MODIFIER')
            row.operator("object.cgmp_toggle_proxy_maskable_assets", text="", depress= obj.CGMP_Asset_Manager.Is_Mask_Active, icon='MOD_MASK')
        else:
            row.label(text="No Proxy Selected")
        row.operator("object.create_proxy_morph", text="", icon='FAKE_USER_OFF')
        if obj:
            row.operator("object.switch_proxy_morph", text = "", depress=obj.CGMP_Asset_Manager.Is_Morph, icon='FAKE_USER_ON')
        else:
            row.label(text="No Proxy Selected")
        row.operator("object.cgmp_spawn_proxy_assets",text="",icon="EXPORT")
        row.operator("object.cgmp_spawn_proxy_assets_raw", text="", icon = "LIGHTPROBE_GRID")

        
        row = box.row(align=True)
        row.operator("object.cgmp_manipulate_material_overrides", text="", icon = "NODE_MATERIAL")
        row.operator("object.cgmp_manipulate_virtual_uvs", text = "", icon = "MOD_UVPROJECT")
        row.operator("object.cgmp_proxy_deploy", text= "Deploy")
        col2 = row.column(align=True)
        col2.active = True if get_deployed_parent_coll(obj, scene) else False
        col2.operator("collection.cgmp_proxy_undeploy", text= "Undeploy")
           
    
    def execute(self, context):  
        return {'FINISHED'}

class CGMP_OT_Show_AssetColl_Menu(bpy.types.Operator):
    bl_idname = "object.cgmp_show_assetcoll_menu"
    bl_label = "Asset Collection Menu"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        obj = context.active_object
        selObjs = context.selected_objects
        layout = self.layout
        scene = context.scene
        coll = context.collection
        scene = context.scene
        wm = context.window_manager

        box = layout.box()
        if not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection:
            box.active = False
        box.label(text = "Asset Collection")
        row = box.column_flow(align=True, columns=3)
        # row = col.row(align=True)
        row.prop(data=coll.CGMP_Collection_Manager, property="ProxyColor", text="Proxy")
        row.prop(data=coll.CGMP_Collection_Manager, property="MorphColor", text="Morph")
        row.prop(data=coll.CGMP_Collection_Manager, property="SubProxyColor", text="Sub Proxy")
        row.prop(data=coll.CGMP_Collection_Manager, property="ShearColor", text="Shear")
        row.prop(data=coll.CGMP_Collection_Manager, property="AssetColor", text="Asset")

        col = box.column(align=True)
        row = col.row(align = True)
        row.label(icon="UV")
        if not (not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection):
            row.prop(data=coll.CGMP_Collection_Manager, property="Standard_UVs", text="")
        else:
            row.label(text="No asset coll selected")
        row.operator("object.set_standard_uvs_all",text="", icon="COLLECTION_COLOR_06")
        row.operator("object.set_standard_uvs", text="", icon="RESTRICT_SELECT_OFF")
        row = col.row(align = True)
        row.label(icon="MATERIAL")
        if not (not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection):
            row.prop(data = coll.CGMP_Collection_Manager, property="Standard_Materials", text="")
        else:
            row.label(text="No asset coll selected")
        row.operator("object.set_standard_material_all",text="", icon="COLLECTION_COLOR_06")
        row.operator("object.set_standard_material", text="", icon="RESTRICT_SELECT_OFF")
        
        col = box.column(align=True)
        row = col.row(align = True)
        row.operator("collection.cgmp_game_asset_structure", text= "",  icon="COLLECTION_NEW")
        op = row.operator("collection.cgmp_toggle_type", text="", icon="COLLECTION_COLOR_08")
        op.type = "Base_Collection"
        op = row.operator("collection.cgmp_toggle_type", text="", icon = "COLLECTION_COLOR_04")
        op.type = "Highpoly_Collection"
        op = row.operator("collection.cgmp_toggle_type", text="", icon="COLLECTION_COLOR_02")
        op.type = "Lowpoly_Collection"
        row.operator("object.cgmp_set_names", text = "", icon="FILE_TEXT")
        row.operator("collection.cgmp_delete_asset_collection", text = "", icon="PANEL_CLOSE")


        
        box = layout.box()
        row = box.row()
        row.operator("object.test_operator")  
    
    def execute(self, context):  
        return {'FINISHED'}

class CGMP_MT_Asset_Menu(bpy.types.Menu):
    bl_label = "CGMP Asset"
    bl_idname = "CGMP_MT_Asset_Menu"

    def poll_undeploy(self, context):
        if context.scene.name == CGMP_VAULT_SCENE:
            return False
        if context.object is None:
            return False
        if get_deployed_parent_coll(context.object, context.scene) is None:
            return False
        return True
    @classmethod
    def poll(self, context):
        return True

    def draw(self, context):
        obj = context.active_object
        selObjs = context.selected_objects
        layout = self.layout
        scene = context.scene
        coll = context.collection
        scene = context.scene
        wm = context.window_manager

        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        row.prop(data=wm.CGMP_Manager, property="display_shear",text="Display Shear", icon="ERROR", toggle=True)
        row = col.row(align=True)
        op = row.operator("object.cgmp_proxy_quality_mode", text="Performance")
        op.mode = 0
        op = row.operator("object.cgmp_proxy_quality_mode", text="Quality Mode")
        op.mode = 1
        row = col.row(align = True)
        row.operator("object.cgmp_proxy_undeploy_all")
        box.label(text = "Proxy")
    
        col = box.column(align=True)
        row = col.row(align = True)
        row.operator("object.cgmp_asset_construct", icon="ASSET_MANAGER", text="")
        row.prop(data=wm.CGMP_Manager, property="folder_coll", text="", icon="COLLECTION_COLOR_05")
        # row = col.row(align = True)
        row.operator("object.cgmp_create_proxy_from_asset", text = "", icon="GHOST_ENABLED")
        row.operator("object.cgmp_transmute_proxies", text="", icon="RNA")
        col.separator(factor = 1)

        
        box = layout.box()
        box.active = True if obj else False
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("object.cgmp_proxy_mode_set_global", text="", icon="RESTRICT_VIEW_OFF")
        if obj:
            row.prop(data=obj.CGMP_Asset_Manager, property="Proxy_Mode", text="", icon= "COLLECTION_COLOR_07")
        else:
            row.label(text = "No proxy selected")
        row = col.row(align=True)
        row.label(text="Recursive Mode")
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text="", icon='RADIOBUT_OFF')
        op.mode = "None" # must be set for some reason
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text="", icon='TRIA_RIGHT')
        op.mode = "Base_Collection"
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text= "", icon= 'TRIA_DOWN')
        op.mode = "Lowpoly_Collection"
        op = row.operator("object.cgmp_proxy_recursive_mode_set", text = "", icon='TRIA_UP')
        op.mode = "Highpoly_Collection"        

        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("object.cgmp_reveal_assets", icon="HIDE_OFF", text = "")
        if obj:
            row.operator("object.cgmp_toggle_proxy_modifier", text = "", depress= obj.CGMP_Asset_Manager.Is_Real_Mesh, icon='MODIFIER')
            row.operator("object.cgmp_toggle_proxy_maskable_assets", text="", depress= obj.CGMP_Asset_Manager.Is_Mask_Active, icon='MOD_MASK')
        else:
            row.label(text="No Proxy Selected")
        row.operator("object.create_proxy_morph", text="", icon='FAKE_USER_OFF')
        if obj:
            row.operator("object.switch_proxy_morph", text = "", depress=obj.CGMP_Asset_Manager.Is_Morph, icon='FAKE_USER_ON')
        else:
            row.label(text="No Proxy Selected")
        row.operator("object.cgmp_spawn_proxy_assets",text="",icon="EXPORT")
        row.operator("object.cgmp_spawn_proxy_assets_raw", text="", icon = "LIGHTPROBE_GRID")

        
        row = box.row(align=True)
        row.operator("object.cgmp_manipulate_material_overrides", text="", icon = "NODE_MATERIAL")
        row.operator("object.cgmp_manipulate_virtual_uvs", text = "", icon = "MOD_UVPROJECT")
        row.operator("object.cgmp_proxy_deploy", text= "Deploy")
        col2 = row.column(align=True)
        col2.active = True if get_deployed_parent_coll(obj, scene) else False
        col2.operator("collection.cgmp_proxy_undeploy", text= "Undeploy")
           

        box = layout.box()
        if not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection:
            box.active = False
        box.label(text = "Asset Collection")
        row = box.column_flow(align=True, columns=3)
        # row = col.row(align=True)
        row.prop(data=coll.CGMP_Collection_Manager, property="ProxyColor", text="Proxy")
        row.prop(data=coll.CGMP_Collection_Manager, property="MorphColor", text="Morph")
        row.prop(data=coll.CGMP_Collection_Manager, property="SubProxyColor", text="Sub Proxy")
        row.prop(data=coll.CGMP_Collection_Manager, property="ShearColor", text="Shear")
        row.prop(data=coll.CGMP_Collection_Manager, property="AssetColor", text="Asset")

        col = box.column(align=True)
        row = col.row(align = True)
        row.label(icon="UV")
        if not (not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection):
            row.prop(data=coll.CGMP_Collection_Manager, property="Standard_UVs", text="")
        else:
            row.label(text="No asset coll selected")
        row.operator("object.set_standard_uvs_all",text="", icon="COLLECTION_COLOR_06")
        row.operator("object.set_standard_uvs", text="", icon="RESTRICT_SELECT_OFF")
        row = col.row(align = True)
        row.label(icon="MATERIAL")
        if not (not coll or not coll.CGMP_Collection_Manager.Is_Asset_Collection):
            row.prop(data = coll.CGMP_Collection_Manager, property="Standard_Materials", text="")
        else:
            row.label(text="No asset coll selected")
        row.operator("object.set_standard_material_all",text="", icon="COLLECTION_COLOR_06")
        row.operator("object.set_standard_material", text="", icon="RESTRICT_SELECT_OFF")
        
        col = box.column(align=True)
        row = col.row(align = True)
        row.operator("collection.cgmp_game_asset_structure", text= "",  icon="COLLECTION_NEW")
        op = row.operator("collection.cgmp_toggle_type", text="", icon="COLLECTION_COLOR_08")
        op.type = "Base_Collection"
        op = row.operator("collection.cgmp_toggle_type", text="", icon = "COLLECTION_COLOR_04")
        op.type = "Highpoly_Collection"
        op = row.operator("collection.cgmp_toggle_type", text="", icon="COLLECTION_COLOR_02")
        op.type = "Lowpoly_Collection"
        row.operator("object.cgmp_set_names", text = "", icon="FILE_TEXT")
        row.operator("collection.cgmp_delete_asset_collection", text = "", icon="PANEL_CLOSE")


        
        box = layout.box()
        row = box.row()
        row.operator("object.test_operator")
          

# !SECTION ####################################################################################
# SECTION class assignment #######################################################

CGMP_classes = (
    CGMP_Manager,
    CGMP_Asset_Manager,
    CGMP_Asset_Material_Overrides,
    CGMP_Collection_Manager,
    CGMP_Collection_Manager_Proxy_Slots,
    CGMP_Asset_VirtUal_UVs_Repack,
    CGMP_Asset_UVs,
    ### operators
    CGMP_OT_Asset_Construct,
    CGMP_OT_Create_Proxy,
    CGMP_OT_Proxy_Deploy,
    CGMP_OT_Proxy_Undeploy,
    CGMP_OT_Proxy_Undeploy_All,
    CGMP_OT_Proxy_Mode_Set_Global,
    CGMP_OT_Toggle_Proxy_Modifiers,
    CGMP_OT_Toggle_Proxy_Maskable_Assets,
    CGMP_OT_Proxy_Quality_Mode,
    CGMP_OT_Proxy_Recursive_Mode_set,
    CGMP_OT_Create_Game_Asset_Structure,
    CGMP_OT_Toggle_Collection_Type,
    CGMP_OT_Reveal_Assets,
    CGMP_OT_Monitor_Deployed_Color,
    CGMP_OT_Transmute_Proxy,
    CGMP_OT_Delete_Asset_Collection,
    CGMP_OT_Switch_Proxy_Morph,
    CGMP_OT_Create_Proxy_Morph,
    CGMP_OT_Set_Standard_UVs_All,
    CGMP_OT_Set_Standard_UVs,
    CGMP_OT_Manipulate_Virtual_UVs,
    CGMP_OT_Set_Standard_Material_All,
    CGMP_OT_Set_Standard_Material,
    CGMP_OT_Manipulate_Material_Overrides,
    CGMP_OT_Set_Names,
    CGMP_OT_Spawn_Proxy_Assets,
    CGMP_OT_Spawn_Proxy_Assets_Raw,
    CGMP_OT_Test_Operator,
    # menus
    CGMP_OT_Show_Proxy_Menu,
    CGMP_OT_Show_AssetColl_Menu,
    CGMP_MT_Asset_Menu,
)

# !SECTION #################################################################################