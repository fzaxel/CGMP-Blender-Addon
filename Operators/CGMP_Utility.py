import bpy
import mathutils
from .. import CGMP_Library as cgmp


# SECTION functions & constants ###############################################################
###############################################################################################
displayTypes = [
    ("TEXTURED", "Textured", "desc"),
    ("SOLID", "Solid", "desc"),
    ("WIRE", "Wire", "desc"),
    ("BOUNDS", "Bounds", "desc"),
]

# !SECTION ####################################################################################
# SECTION custom properties ###################################################################
def registerPropGroups():
    bpy.types.Scene.CGMP_Utility = bpy.props.PointerProperty(type=Utility_Properties)


def unregisterPropGroups():
    del bpy.types.Scene.CGMP_Utility

class Utility_Properties(bpy.types.PropertyGroup):
    UnifiedSizeFactor : bpy.props.FloatProperty(name="Unified Size factor", default=1)




# !SECTION ####################################################################################
# SECTION operators ###########################################################################
class CGMP_OT_AutoSmoothOn(bpy.types.Operator):
    """Automatically enables and configures the auto smooth shading for selected mesh objects."""
    bl_idname = "object.cgmp_turn_on_auto_smooth"
    bl_label = "Full Auto Smooth"

    @classmethod
    def poll(cls, context):
        if context.selected_objects is None:
            return False
        return True
    def execute(self, context):
        obj = context.active_object
        if obj is not None:
            obj.select_set(True)
        selectedObj = context.selected_objects
        for selObj in selectedObj:
            if selObj.type != "MESH":
                continue
            selObj.data.use_auto_smooth = True
            selObj.data.auto_smooth_angle = 3.141593
        return {"FINISHED"}


class CGMP__OT__Bounding_Box_Origin(bpy.types.Operator):
    """Set Origin to Bounding Box"""
    bl_idname = "object.cgmp_origintoboundingbox"
    bl_label = "Origin to Bounding Box"

    boundingBoxPivots = [
        ("-1", "Floor", "desc"),
        ("0", "Left Front Bottom", "desc"),
        ("1", "Left Front Ceiling", "desc"),
        ("2", "Left Back Ceiling", "desc"),
        ("3", "Left Back Bottom", "desc"),
        ("4", "Right Front Bottom", "desc"),
        ("5", "Right Front Ceiling", "desc"),
        ("6", "Right Back Ceiling", "desc"),
        ("7", "Right Back Bottom", "desc"),
    ]
    setting: bpy.props.EnumProperty(
        items=boundingBoxPivots, name="Bounding Box Origin Setting", default="0"
    )

    @classmethod
    def poll(self, context):
        return context.active_object

    def execute(self, context: bpy.types.Context):
        prevCursorLoc = context.scene.cursor.location.copy()  # get values not pointer
        context.active_object.select_set(True)
        selObjs = context.selected_objects

        def bounding_box_verts(index):
            for obj in selObjs:
                bb = obj.bound_box
                point = mathutils.Vector(bb[index])
                point = obj.matrix_world @ point
                context.scene.cursor.location = point
                bpy.ops.object.origin_set(
                    {"selected_editable_objects": [obj]},
                    type="ORIGIN_CURSOR",
                )

        if self.setting == "-1":
            for obj in selObjs:
                bb = obj.bound_box
                bb0V = mathutils.Vector(bb[0])
                bb7V = mathutils.Vector(bb[7])
                midPoint = bb0V + 0.5 * (bb7V - bb0V)
                midPoint = obj.matrix_world @ midPoint
                context.scene.cursor.location = midPoint
                bpy.ops.object.origin_set(
                    {"selected_editable_objects": [obj]}, type="ORIGIN_CURSOR"
                )
        elif self.setting == "0":
            bounding_box_verts(0)
        elif self.setting == "1":
            bounding_box_verts(1)
        elif self.setting == "2":
            bounding_box_verts(2)
        elif self.setting == "3":
            bounding_box_verts(3)
        elif self.setting == "4":
            bounding_box_verts(4)
        elif self.setting == "5":
            bounding_box_verts(5)
        elif self.setting == "6":
            bounding_box_verts(6)
        elif self.setting == "7":
            bounding_box_verts(7)
        context.scene.cursor.location = prevCursorLoc
        return {"FINISHED"}


class CGMP__OT__FromCursorToCenter(bpy.types.Operator):
    """Offset Objects by 3D Cursor to World Center"""
    bl_idname = "object.cgmp_cursor_to_world_center"
    bl_label = "From Cursor To World Center"

    @classmethod
    def poll(self, context):
        return len(context.selected_objects) != 0 or context.active_object is not None

    def execute(self, context: bpy.types.Context):
        obj = context.active_object
        if obj is not None:
            obj.select_set(True)
        selObjs = context.selected_objects
        cursorLoc = context.scene.cursor.location
        for selObj in selObjs:
            selObj.location -= cursorLoc
        return {"FINISHED"}


class CGMP__OT__ActiveToCursor(bpy.types.Operator):
    """Move Selected Objects to 3D Cursor"""
    bl_idname = "object.cgmp_active_to_cursor"
    bl_label = "Active Object to Cursor"

    @classmethod
    def poll(self, context):
        return context.active_object or context.active_object is not None

    def execute(self, context: bpy.types.Context):
        obj = context.active_object
        if obj is not None:
            obj.select_set(True)
        selObj = context.selected_objects
        cursorLoc = context.scene.cursor.location
        activeLocation = context.active_object.location
        offset = activeLocation - cursorLoc
        for obj in selObj:
            obj.location -= offset
        return {"FINISHED"}


class CGMP__OT__UnifyDimension(bpy.types.Operator):
    '''Set Objects to sepcified Size'''
    bl_idname = "object.cgmp_unifydimension"
    bl_label = "Unify Dimension"

    @classmethod
    def poll(self, context):
        return context.active_object

    def execute(self, context):
        selObjs = context.selected_objects
        if not selObjs.__contains__(context.active_object):
            selObjs.append(context.active_object)
        for object in selObjs:
            size = max(object.dimensions[0], object.dimensions[1], object.dimensions[2])
            scale = 1 / size
            object.scale *= scale * context.scene.CGMP_Utility.UnifiedSizeFactor
        return {"FINISHED"}


class CGMP__OT__Set_Draw_Type(bpy.types.Operator):
    '''Set Objects` draw type'''
    bl_idname = "object.cgmp_set_draw_type"
    bl_label = "Set Draw Type"
    settings: bpy.props.EnumProperty(items=displayTypes, default="TEXTURED")

    @classmethod
    def poll(self, context):
        return context.active_object

    def execute(self, context):
        C = context
        C.active_object.select_set(True)
        selObjects = C.selected_objects
        for obj in selObjects:
            if obj.type != "MESH":
                continue
            obj.display_type = self.settings
        return {"FINISHED"}


class CGMP__OT__Select_by_Draw_Type(bpy.types.Operator):
    '''Select Objects by Draw Type'''
    bl_idname = "object.cgmp_select_by_draw_type"
    bl_label = "Select by Draw Type"
    settings: bpy.props.EnumProperty(items=displayTypes, default="TEXTURED")

    @classmethod
    def poll(self, context):
        return context.selectable_objects

    def execute(self, context):
        C = context
        a_obj = C.active_object
        for obj in C.selectable_objects:
            if obj.type != "MESH":
                continue
            if obj.display_type == self.settings:
                obj.select_set(True)
            if a_obj is None:
                continue
            if a_obj.select_get() is False and a_obj.display_type != self.settings:
                C.view_layer.objects.active = None
        return {"FINISHED"}


# !SECTION ####################################################################################
# SECTION menus ###############################################################################

class CGMP_OT_Show_Utility_Menu(bpy.types.Operator):
    bl_idname = "object.cgmp_show_utility_menu"
    bl_label = "Asset Utility Menu"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        selObjs = context.selected_objects
        layout = self.layout
        scene = context.scene

        box = layout.box()
        row = box.row(align=True)
        row.label(icon= "PIVOT_CURSOR")
        row.operator("object.cgmp_active_to_cursor", text="Active to Cursor")
        row.operator("object.cgmp_cursor_to_world_center", text = "Cursor Offset")

        row = box.row(align=True)
        row.operator_menu_enum("object.cgmp_origintoboundingbox", property="setting", icon="PIVOT_BOUNDBOX")

        row = box.row(align=True)
        row.label(icon= "CON_SIZELIMIT")
        row.operator("object.cgmp_unifydimension")
        row.prop(data=scene.CGMP_Utility, property="UnifiedSizeFactor", text="")

        row = box.row(align=True)
        row.label(icon= "SHADING_WIRE")
        row.operator_menu_enum("object.cgmp_set_draw_type", property="settings")
        row.operator_menu_enum("object.cgmp_select_by_draw_type", property="settings")

        col = box.column()
        col.operator("object.cgmp_turn_on_auto_smooth", text = "Auto Smooth")
    
    
    def execute(self, context):  
        return {'FINISHED'}



class CGMP_PT_Utlility_Menu(bpy.types.Menu):
    bl_label = "CGMP Utility"
    bl_idname = "CGMP_MT_Utility"
    # bl_owner_id = "OBJECT_PT_CGMP"

    def draw(self, context):
        selObjs = context.selected_objects
        layout = self.layout
        scene = context.scene

        box = layout.box()
        row = box.row(align=True)
        row.label(icon= "PIVOT_CURSOR")
        row.operator("object.cgmp_active_to_cursor", text="Active to Cursor")
        row.operator("object.cgmp_cursor_to_world_center", text = "Cursor Offset")

        row = box.row(align=True)
        row.operator_menu_enum("object.cgmp_origintoboundingbox", property="setting", icon="PIVOT_BOUNDBOX")

        row = box.row(align=True)
        row.label(icon= "CON_SIZELIMIT")
        row.operator("object.cgmp_unifydimension")
        row.prop(data=scene.CGMP_Utility, property="UnifiedSizeFactor", text="")

        row = box.row(align=True)
        row.label(icon= "SHADING_WIRE")
        row.operator_menu_enum("object.cgmp_set_draw_type", property="settings")
        row.operator_menu_enum("object.cgmp_select_by_draw_type", property="settings")

        col = box.column()
        col.operator("object.cgmp_turn_on_auto_smooth", text = "Auto Smooth")


# !SECTION ####################################################################################


CGMP_classes = (
    Utility_Properties,
    CGMP_OT_AutoSmoothOn,
    CGMP__OT__Bounding_Box_Origin,
    CGMP__OT__FromCursorToCenter,
    CGMP__OT__ActiveToCursor,
    CGMP__OT__UnifyDimension,
    CGMP__OT__Set_Draw_Type,
    CGMP__OT__Select_by_Draw_Type,
    CGMP_OT_Show_Utility_Menu,
    CGMP_PT_Utlility_Menu,
)
