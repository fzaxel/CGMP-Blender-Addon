import bpy
import os
from mathutils import Matrix

def get_collection_hierarchy(root_coll, target_coll, list = None):
    if not list:
        list = []
    def recursive(root_coll, current, list):
        for coll in root_coll.children_recursive:
            if current.name in coll.children:
                list.append(coll)
                break
        else:
            return
        recursive(root_coll, coll, list)
    recursive(root_coll, target_coll, list)
    return list
    
def get_selection(context):
    a_obj = context.view_layer.objects.active
    sel_objs = context.selected_objects
    return a_obj, sel_objs

def get_layer_collection(layer_collection, name):
    if layer_collection.name == name:
        return layer_collection
    for child_layer_collection in layer_collection.children:
        found = get_layer_collection(child_layer_collection, name)
        if found:
            return found
    return None      

def get_files_by_extension(directory: str, extension_type: str, include_subdirectories: bool = False):
    if include_subdirectories:
        for walk in os.walk(directory, topdown=True, onerror=None, followlinks=True):
            for file in walk[2]:
                if file.endswith("." + extension_type) or file.endswith(
                    "." + extension_type.upper()
                ):
                    yield os.join(walk[0], + file)
    else:
        for file in os.listdir(directory):
            if file.endswith("." + extension_type) or file.endswith(
                "." + extension_type.upper()
            ):
                yield os.join(directory, file)

def poll_active_mesh(context):
    if context.active_object is None:
        return False
    if context.active_object.type != "MESH":
        return False
    return True

def message(message="", title="", icon="INFO"):
    def draw(self, context):
        self.layout.label(text=message)
    bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)

def copy_attributes(receiver, donor, exclude_name=False, exclude_data=False, exclude_set=set([])):
    # https://blender.stackexchange.com/questions/4878/how-to-copy-modifiers-with-attribute-values-from-active-object-to-selected-objec
    # get names of writable properties
    if exclude_name is True:
        exclude_set.union({"name"})
        exclude_set.union({"name_full"})
    if exclude_data is True:
        exclude_set.union({"data"})
    properties = []
    for p in donor.bl_rna.properties:
        if not p.is_readonly:
            if not exclude_set.__contains__(p.name):
                properties.append(p.identifier)
    # copy properties to modifier// propably bug with use_mesh_mirror_y
    for prop in properties:
        try:
            setattr(receiver, prop, getattr(donor, prop))
        except:
            continue

def inverse_world_matrix(obj):
    # Decompose the world matrix into translation, rotation, and scale
    loc, rot, scale = obj.matrix_world.decompose()

    # Compute the inverse transformation
    inverse_translation = Matrix.Translation(-loc)
    inverse_rotation = rot.to_matrix().to_4x4().inverted()
    inverse_scale = Matrix.Scale(1/scale.x, 4, (1, 0, 0)) @ Matrix.Scale(1/scale.y, 4, (0, 1, 0)) @ Matrix.Scale(1/scale.z, 4, (0, 0, 1))

    # Combine the inverses
    inverse_transform =  inverse_scale @ inverse_rotation @ inverse_translation
    return inverse_transform

def is_identical_color(col1, col2, error):
    for index, cmp in enumerate(col1):
        if cmp + error < col2[index] or cmp - error > col2[index]:
            return False
    return True

def create_single_prop_driver(target_data:(bpy.types.Object, str, int), source_data: (bpy.types.Object, str), expression: str):
        '''target_data: object, target_property, index -> obj, location, 0
        source_data: object, source_property -> proxy, scale[0]
        expression: -> var * -1'''
        fcurve = target_data[0].driver_add(target_data[1], target_data[2])
        driver_var = fcurve.driver.variables.new()
        driver_var.name = "var"
        driver_var.type="SINGLE_PROP"
        driver_var.targets[0].id = source_data[0]
        driver_var.targets[0].data_path = source_data[1]
        fcurve.driver.expression = expression

def world_to_basis(proxy, obj): # from copy attributes addon
    """put world coords of active as basis coords of ob"""
    local = proxy.parent.matrix_world.inverted() @ obj.matrix_world
    P = proxy.matrix_basis @ proxy.matrix_local.inverted()
    mat = P @ local
    return(mat)

def has_matrix_shear(matrix):
    # Decompose the matrix
    loc, rot, scale = matrix.decompose()
    
    # Remove the rotation from the matrix
    rot_inv = rot.to_matrix().inverted().to_4x4()
    scale_shear_matrix = rot_inv @ matrix

    # Check for non-zero off-diagonal elements in the upper-left 3x3 part
    for i in range(3):
        for j in range(3):
            if i != j and abs(scale_shear_matrix[i][j]) > 1e-6:
                return True
    return False

##############################################################



'''
class Utility:
    # ------------constants-----------------
    PREFIX_T_ = "T_"
    SHADER_AMBIENT_MIX = "combine AO"
    SHADER_SEPARATE_MASK = "separate mask"
    SHADER_NORMAL_MAPPING = "normal mapping"
    IMG_DATA_TYPE_PNG = ".png"
    SUFFIX_AA = "_AA"
    SUFFIX_MRAOS = "_MRAOS"
    SUFFIX_N = "_N"
    SUFFIX_E = "_E"

    # ------------function--------


 

class Pipeline:
    # -------------Constants--------------
    # Types
    TYPE_FLOW = 1
    TYPE_BAKELAYER = 2
    TYPE_BAKELAYER_SUB = 3
    TYPE_ASSET = 4
    TYPE_NONE = 0

    # Bake Layer types
    BL_NONE = 0
    BL_OBJECT = 1
    BL_COLLECTION = 2

    UV_NONE = ""

    COLOR_HIDDEN = [0.049231, 0.081988, 0.39397, 1]

    # asset layer

    noSharedUVMaps = [(UV_NONE, "None", "desc")]
    sharedUVMaps = []
    # ------------functions--------------------
    def createShaderNode(mat, name, shaderType, locX=0, locY=0):

        if mat.node_tree.nodes.find(name) != -1:
            node = mat.node_tree.nodes[name]
        else:
            node = mat.node_tree.nodes.new(shaderType)
            node.name = name
        node.location = [locX, locY]
        return node

    def set_enum_uvmaps(self, context):
        coll = self.id_data
        uvSets = []
        for obj in coll.all_objects:
            if obj.type != "MESH":
                continue
            nameSet = {uvMap.name for uvMap in obj.data.uv_layers}
            uvSets.append(nameSet)
        if len(uvSets) > 0:
            masterUvSet = set(uvSets[0])
        else:
            return Pipeline.noSharedUVMaps
        for uvSet in uvSets:
            masterUvSet.intersection_update(uvSet)
        if len(masterUvSet) == 0:
            return Pipeline.noSharedUVMaps
        Pipeline.sharedUVMaps.clear()
        for sharedUV in masterUvSet:
            Pipeline.sharedUVMaps.append((sharedUV, sharedUV, "desc"))
        return Pipeline.sharedUVMaps


class Linking:
    # -------------Constants--------------
    COLL_LINK_DATANAME = "_AP_Link_Data"
    COLL_LINK_OBJECTNAME = "_AP_Collection_Link"

    MOD_APPLY = "1"
    MOD_CARRY = "2"
    MOD_IGNORE = "3"

    FILTER_NONE = "NONE"
    FILTER_MESH = "MESH"
    FILTER_CURVE = "CURVE"
    FILTER_EMPTY = "EMPTY"
    FILTER_LATTICE = "LATTICE"
    FILTER_ARMATURE = "ARMATURE"
    FILTER_LIGHT = "LIGHT"
    FILTER_TEXT = "FONT"
    FILTER_OTHER = "OTHER"

    selection_by_type = [
        (FILTER_NONE, "None", ""),
        (FILTER_MESH, "Mesh", ""),
        (FILTER_CURVE, "Curve", ""),
        (FILTER_EMPTY, "Empty", ""),
        (FILTER_LATTICE, "Lattice", ""),
        (FILTER_ARMATURE, "Armature", ""),
        (FILTER_LIGHT, "Light", ""),
        (FILTER_TEXT, "Text", ""),
        (FILTER_OTHER, "Other", ""),
    ]
    modSettings = [
        (MOD_APPLY, "Apply", "desc"),
        (MOD_CARRY, "Carry", "desc2"),
        (MOD_IGNORE, "Ignore", "desc3"),
    ]

    modSettings2 = [
        (MOD_CARRY, "Carry", "desc2"),
        (MOD_IGNORE, "Ignore", "desc3"),
    ]

    modSettings3 = [
        (MOD_IGNORE, "Ignore", "desc3"),
    ]

    # ------------functions--------------------
    def set_enum_modSettings_list(self, context):
        if self.type == "MESH":
            return Linking.modSettings

        else:
            return Linking.modSettings2

    def perform_standard_link(
        obj: bpy.types.Object,
        dObj: bpy.types.Object,
        cObj: bpy.types.Object,
        modifierList: bpy.types.PropertyGroup,
        indexStart: int = -1,
        indexEnd: int = -1,
        transformMatrix: mathutils.Matrix() = mathutils.Matrix(),
    ):
        hasData = True
        try:
            cObjDataName = cObj.data.name
            cObjData = cObj.data
        except:
            hasData = False
        cObjName = cObj.name
        Linking.copyAttributes(obj, cObj)
        cObj.name = cObjName
        cObj.matrix_world = transformMatrix
        if hasData is False:
            return
        cObjType = cObj.type
        cObj.data = cObjData  # after copy attributes set back to original
        dObjData_copy = dObj.data.copy()
        cObj.data.user_remap(dObjData_copy)
        # painfull delete
        if cObjType == "ARMATURE":
            bpy.data.armatures.remove(cObjData)
        elif cObjType == "CURVE":
            bpy.data.curves.remove(cObjData)
        elif cObjType == "CAMERA":
            bpy.data.cameras.remove(cObjData)
        elif cObjType == "MESH":
            bpy.data.meshes.remove(cObjData)
        elif cObjType == "LATTICE":
            bpy.data.lattices.remove(cObjData)
        elif cObjType == "META":
            bpy.data.metaballs.remove(cObjData)
        elif cObjType == "LIGHT":
            bpy.data.lights.remove(cObjData)
        elif cObjType == "LIGHT_PROBE":
            bpy.data.lightprobes.remove(cObjData)
        elif cObjType == "SPEAKER":
            bpy.data.speakers.remove(cObjData)
        elif cObjType == "SURFACE":
            bpy.data.curves.remove(cObjData)
        elif cObjType == "FONT":
            bpy.data.curves.remove(cObjData)
        elif cObjType == "VOLUME":
            bpy.data.volumes.remove(cObjData)
        dObjData_copy.name = cObjDataName

        # transfer carry mods
        if indexStart == indexEnd:
            return
        Linking.transfer_carry_modifiers(modifierList, obj, dObj, indexStart, indexEnd)

    def perform_mesh_link(
        context: bpy.types.Context,
        obj: bpy.types.Object,
        dObj: bpy.types.Object,
        cObj: bpy.types.Object,
        modifierList: bpy.types.PropertyGroup,
        indexStart: int = -1,
        indexEnd: int = -1,
        applyAll: bool = False,
        transformMatrix: mathutils.Matrix() = mathutils.Matrix(),
    ):

        # transfer ModList state to Donor_Object
        if indexStart != indexEnd and applyAll is False:
            Linking.transfer_carry_modifiers(
                modifierList, obj, dObj, indexStart, indexEnd
            )
            # safe donor modifier state
            dObjModSettings = []
            for dMod in dObj.modifiers:
                dObjModSettings.append(dMod.show_viewport)
            # set donor mod view for evaluated copy
            index = 0
            for x in range(indexStart, indexEnd):
                modState = modifierList[x].Modifier_Setting
                if modState == Linking.MOD_APPLY or applyAll:
                    dObj.modifiers[index].show_viewport = True
                else:
                    dObj.modifiers[index].show_viewport = False
                index += 1
        # transfer mesh data
        depsgraph = context.evaluated_depsgraph_get()
        eval_dObj = dObj.evaluated_get(depsgraph)
        dMesh_copy = bpy.data.meshes.new_from_object(
            object=eval_dObj, preserve_all_data_layers=True, depsgraph=depsgraph
        )
        dMesh_copy.transform(transformMatrix)
        cObjMesh = cObj.data
        cObjMeshName = cObjMesh.name
        cObj.data.user_remap(dMesh_copy)
        bpy.data.meshes.remove(cObjMesh)
        dMesh_copy.name = cObjMeshName
        cObj.data.update()

        # revert Donor_Object modifier state
        if applyAll is True:
            return
        if indexStart != indexEnd:
            for index, dMod in enumerate(dObj.modifiers):
                dMod.show_viewport = dObjModSettings[index]

    def derive_object_modifiers_indices(
        dObjList: bpy.types.PropertyGroup, dObj: bpy.types.Object
    ):
        indexStart = 0
        indexEnd = 0
        for objItem in dObjList:
            if objItem.donor_obj == dObj:
                break
            if objItem.donor_obj is not None:
                indexStart += len(objItem.donor_obj.modifiers)
        indexEnd = indexStart + len(dObj.modifiers)
        return indexStart, indexEnd

    def derive_modifier_coll_object_indices(
        obj: bpy.types.Object, dObj: bpy.types.Object, dColl: bpy.types.Collection
    ):
        indexStart = 0
        indexEnd = 0
        for dCollItem in obj.APlink_coll:
            if dCollItem.donor_coll is None:
                continue
            if dCollItem.include_coll_children == False:
                for dCollObj in dCollItem.donor_coll.objects:
                    if dCollObj == dObj and dCollItem.donor_coll == dColl:
                        indexEnd = indexStart + len(dObj.modifiers)
                        return indexStart, indexEnd
                    indexStart += len(dCollObj.modifiers)

            else:
                for dCollObj in dCollItem.donor_coll.all_objects:
                    if dCollObj == dObj and dCollItem.donor_coll == dColl:
                        indexEnd = indexStart + len(dObj.modifiers)
                        return indexStart, indexEnd
                    indexStart += len(dCollObj.modifiers)

    def derive_selected_collection_object_index(dCollList, dObj, dColl):
        index = 0
        for collItem in dCollList:
            coll = collItem.donor_coll
            if coll is None:
                continue

            if collItem.include_coll_children is False:
                for cObj in coll.objects:
                    if coll == dColl and cObj == dObj:
                        return index
                    index += 1
            else:
                for cObj in coll.all_objects:
                    if coll == dColl and cObj == dObj:
                        return index
                    index += 1

    def transfer_carry_modifiers(
        modifierList: bpy.types.PropertyGroup,
        obj: bpy.types.Object,
        dObj: bpy.types.Object,
        indexStart: int,
        indexEnd: int,
    ):
        # transfer carry modifers
        index = 0
        dModPosIndex = 0
        if indexStart == 0 and indexEnd == 0:
            return

        for x in range(indexStart, indexEnd):
            modState = modifierList[x].Modifier_Setting
            if modState == Linking.MOD_CARRY:
                dObjMod = dObj.modifiers[index]
                objMod = obj.modifiers.get(dObjMod.name)
                if objMod is None:
                    objMod = obj.modifiers.new(name=dObjMod.name, type=dObjMod.type)
                Linking.copyAttributes(objMod, dObjMod)

                # match stack order
                bpy.ops.object.modifier_move_to_index(
                    {"object": obj}, modifier=objMod.name, index=dModPosIndex
                )  # using context override
                dModPosIndex += 1
            index += 1

    def derive_translation_matrix(offsetM, rotationM, scaleM):
        mat_loc = mathutils.Matrix.Translation((offsetM[0], offsetM[1], offsetM[2]))
        mat_rot = (
            mathutils.Matrix.Rotation(math.radians(rotationM[2]), 4, "Z")
            @ mathutils.Matrix.Rotation(math.radians(rotationM[1]), 4, "Y")
            @ mathutils.Matrix.Rotation(math.radians(rotationM[0]), 4, "X")
        )
        mat_scale = (
            mathutils.Matrix.Scale(scaleM[0], 4, (1.0, 0.0, 0.0))
            @ mathutils.Matrix.Scale(scaleM[1], 4, (0.0, 1.0, 0.0))
            @ mathutils.Matrix.Scale(scaleM[2], 4, (0.0, 0.0, 1.0))
        )
        return mat_loc @ mat_rot @ mat_scale

    def derive_transformMatrix_object(obj: bpy.types.Object, index: int):
        offset = obj.APlink_obj[index].custom_offset
        rot = obj.APlink_obj[index].custom_rotation
        scale = obj.APlink_obj[index].custom_scale
        return Linking.derive_translation_matrix(offset, rot, scale)

    def derive_transformMatrix_collection(obj: bpy.types.Object, index: int):
        offset = obj.APlink_coll_objs[index].custom_offset
        rot = obj.APlink_coll_objs[index].custom_rotation
        scale = obj.APlink_coll_objs[index].custom_scale
        return Linking.derive_translation_matrix(offset, rot, scale)

    def update_color(obj):
        # store in prop for next session
        apColor = (
            0.25999999046325684,
            0.0989999994635582,
            0.6899999976158142,
            1.0,
        )  # precision issue when comparing otherwise
        objColor = (obj.color[0], obj.color[1], obj.color[2], obj.color[3])

        if len(obj.APlink_obj) > 1 or len(obj.APlink_coll) > 1:
            if obj.APlink_manager.flag_color is True:
                return
            else:
                obj.APlink_manager.saved_color = obj.color
                obj.color = apColor
                obj.APlink_manager.Color = apColor
                obj.APlink_manager.flag_color = True

        else:
            if obj.APlink_manager.flag_color is True:
                obj.color = obj.APlink_manager.saved_color
                obj.APlink_manager.flag_color = False
'''




# class CGMP_OT_Monitor_Deployed_Color(bpy.types.Operator):
#     bl_idname = "object.cgmp_monitor_deployed_color"
#     bl_label = "Monitor Color of Deployed Assets"
#     bl_options = {'REGISTER', 'UNDO'}

#     _timer = None
#     _global_undo = 32
    
#     def modal(self, context, event):
#         if event.type == 'TIMER':
#             context.preferences.edit.undo_steps = 0
#             # find proper collections
#             deployed_colls = [coll for coll in context.scene.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Deployed is True]
#             other_colls = [coll for coll in context.scene.collection.children_recursive if coll.CGMP_Collection_Manager.Is_Deployed is False]
#             if not deployed_colls:
#                 context.preferences.edit.undo_steps = self._global_undo
#                 return {'FINISHED'}

#             # Set color to asset color for added objects
#             # TODO create list of objects which have color properties
#             # TODO handle the child of constraint on removal
#             for coll in deployed_colls:
#                 for obj in coll.all_objects:
#                     if obj.color != coll.CGMP_Collection_Manager.AssetColor:
#                         obj.color = coll.CGMP_Collection_Manager.AssetColor

#             for coll in other_colls:
#                 # Set color to white for removed objects
#                 #TODO handle proper proxy colors
#                 for obj in coll.all_objects:
#                     if obj.color is coll.CGMP_Collection_Manager.AssetColor:
#                         obj.color = (1,1,1,1)
#             context.preferences.edit.undo_steps = self._global_undo

#         return {'PASS_THROUGH'}
    
#     def cancel(self, context):
#         context.window_manager.event_timer_remove(self._timer)
#         context.preferences.edit.undo_steps = self._global_undo


#     def execute(self, context):
#         target_collection = bpy.data.collections.get("Target_Collection")
#         if target_collection:
#             self.objects_in_collection = set(target_collection.objects)
#         self._timer = context.window_manager.event_timer_add(0.5, window=context.window)
#         context.window_manager.modal_handler_add(self)
#         self._global_undo = context.preferences.edit.undo_steps
#         return {'RUNNING_MODAL'}