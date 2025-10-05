import bpy
import datetime
from .. import CGMP_Library as cgmp

# SECTION functions & constants ###############################################################
###############################################################################################

def get_save_stack_name(self):
    return self["CGMP_Object_Backup_Name"]

def set_save_stack_name(self, value):
    if value != "":
        self["CGMP_Object_Backup_Name"] = value

# !SECTION ####################################################################################
# SECTION custom properties ###################################################################
def registerPropGroups():
    bpy.types.Object.CGMP_Save_Stack = bpy.props.CollectionProperty(type=CGMP_Save_Stack)

def unregisterPropGroups():
    del bpy.types.Object.CGMP_Save_Stack

class CGMP_Save_Stack(bpy.types.PropertyGroup):
    CGMP_Object_Backup: bpy.props.PointerProperty(type=bpy.types.Object, name="Save Stack Backup")
    CGMP_Object_Backup_Name: bpy.props.StringProperty(name="Backup_Name", get=get_save_stack_name, set=set_save_stack_name, default="unnamed")

# !SECTION ####################################################################################
# SECTION operators ###########################################################################

class CGMP_OT_SafeState_Add(bpy.types.Operator):
    bl_idname = "cgmp.safe_state_add"
    bl_label = "Add Safe State"

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if context.active_object.mode != 'OBJECT':
            return False
        return cgmp.poll_active_mesh(context)

    def execute(self, context):
        obj = context.active_object
        date = str(datetime.datetime.now())
        selection = set(context.selected_objects)
        c_override = {'selected_objects': [obj,],}

        bpy.ops.object.duplicate(c_override)
        ba_obj = set(context.selected_objects).difference(selection).pop()
        ba_obj.CGMP_Save_Stack.clear()
        ba_obj.select_set(False)
        context.view_layer.objects.active = obj
        obj.select_set(True)
        for u_coll in ba_obj.users_collection:
            u_coll.objects.unlink(ba_obj)
        ba_obj.data.name = obj.data.name + "-" + date
        ba_obj.name = obj.data.name + "-" + date
        save_slot = obj.CGMP_Save_Stack.add()
        save_slot.CGMP_Object_Backup = ba_obj
        save_slot.CGMP_Object_Backup_Name = ba_obj.name

        if obj.CGMP_Asset_Manager.Stack_Size > 0:
            if len(obj.CGMP_Save_Stack) > obj.CGMP_Asset_Manager.Stack_Size:
                obj.CGMP_Save_Stack.remove(0)

        return {"FINISHED"}


class CGMP_OT_SafeState_Remove(bpy.types.Operator):
    bl_idname = "cgmp.safe_state_remove"
    bl_label = "Remove Safe State"

    index: bpy.props.IntProperty(name="Index")

    @classmethod
    def poll(self, context: bpy.types.Context):
        return cgmp.poll_active_mesh(context)

    def execute(self, context):
        obj = context.view_layer.objects.active
        obj.CGMP_Save_Stack.remove(self.index)
        return {"FINISHED"}


class CGMP_OT_Save_State_Recall(bpy.types.Operator):
    bl_idname = "cgmp.save_state_recall"
    bl_label = "Recall the Safe State"

    index: bpy.props.IntProperty(name="Index")

    def copy_custom_property(self, source_obj, target_obj):
        # Clear existing entries in the target object's custom property group
        target_obj.CGMP_Save_Stack.clear()

        # Loop through each item in the source object's custom property group
        for item in source_obj.CGMP_Save_Stack:
            new_item = target_obj.CGMP_Save_Stack.add()
            new_item.CGMP_Object_Backup = item.CGMP_Object_Backup
            new_item.CGMP_Object_Backup_Name = item.CGMP_Object_Backup_Name

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if context.active_object.mode != 'OBJECT':
            return False
        return cgmp.poll_active_mesh(context)

    def execute(self, context):
        obj = context.view_layer.objects.active
        ba_obj = obj.CGMP_Save_Stack[self.index].CGMP_Object_Backup

        obj.CGMP_Save_Stack.remove(self.index)
        bpy.ops.cgmp.safe_state_add()
        self.copy_custom_property(obj, ba_obj)
        obj.CGMP_Save_Stack.clear()

        obj.select_set(False)
        for u_coll in obj.users_collection:
            u_coll.objects.unlink(obj)
            u_coll.objects.link(ba_obj)
        ba_obj.select_set(True)
        context.view_layer.objects.active = ba_obj
    
        return {"FINISHED"}


class CGMP_OT_Safe_State_Spawn(bpy.types.Operator):
    bl_idname = "cgmp.safe_state_spawn"
    bl_label = "Spawn Safe State"

    index : bpy.props.IntProperty(name="Index")

    @classmethod
    def poll(self, context: bpy.types.Context):
        if not context.object:
            return False
        if context.active_object.mode != 'OBJECT':
            return False
        return cgmp.poll_active_mesh(context)

    def execute(self, context):
        obj = context.active_object
        ba_obj = obj.CGMP_Save_Stack[self.index].CGMP_Object_Backup
        u_colls = obj.users_collection
        
        bpy.ops.object.select_all(action='DESELECT')
        for coll in u_colls:
            coll.objects.link(ba_obj)
        c_override = {'selected_objects': [ba_obj,],}
        bpy.ops.object.duplicate(c_override)
        context.view_layer.objects.active = context.selected_objects[0]
        for coll in u_colls:
            coll.objects.unlink(ba_obj)
        
       
        return {"FINISHED"}

# !SECTION ####################################################################################
# SECTION menus ###############################################################################


class CGMP_OT_Show_Save_Stack_Menu(bpy.types.Operator):
    bl_idname = "object.cgmp_show_savestack_menu"
    bl_label = "Save Stack Menu"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        obj = context.object
        layout = self.layout
        scene = context.scene

        box = layout.box()
        row = box.row(align=True)

        row.label(text="", icon="TEMP")
        if not obj:
            box.active = False
        elif obj.type != "MESH":
            box.active = False
        row.operator("cgmp.safe_state_add", icon="ADD")
        if obj:
            row.prop(data=obj.CGMP_Asset_Manager, property="Stack_Size")
        else: 
            row.label(text="No Object selected")
        return
        for index, slot in enumerate(reversed(obj.CGMP_Save_Stack)):
            rev_index = len(obj.CGMP_Save_Stack) - 1 - index
            row = box.row(align = True)
            row.prop(data=slot, property="CGMP_Object_Backup_Name", icon_only= True)
            operator = row.operator("cgmp.save_state_recall",icon="RECOVER_LAST", text="")
            operator.index = rev_index
            operator = row.operator("cgmp.safe_state_spawn",icon="ADD", text = "")
            operator.index = rev_index
            operator = row.operator("cgmp.safe_state_remove", icon = "TRASH", text ="")
            operator.index = rev_index
    
    def execute(self, context):  
        return {'FINISHED'}

class CGMP_MT_Save_Stack_Menu(bpy.types.Menu):
    bl_label = "CGMP Save Stack"
    bl_idname = "CGMP_MT_Save_Stack_Menu"

    @classmethod
    def poll(self, context):
        return True

    def draw(self, context):
        obj = context.object
        layout = self.layout
        scene = context.scene

        box = layout.box()
        row = box.row(align=True)

        row.label(text="", icon="TEMP")
        if not obj:
            box.active = False
        elif obj.type != "MESH":
            box.active = False
        row.operator("cgmp.safe_state_add", icon="ADD")
        if obj:
            row.prop(data=obj.CGMP_Asset_Manager, property="Stack_Size")
        else:
            row.label(text = "No Object selected")
        return
        for index, slot in enumerate(reversed(obj.CGMP_Save_Stack)):
            rev_index = len(obj.CGMP_Save_Stack) - 1 - index
            row = box.row(align = True)
            row.prop(data=slot, property="CGMP_Object_Backup_Name", icon_only= True)
            operator = row.operator("cgmp.save_state_recall",icon="RECOVER_LAST", text="")
            operator.index = rev_index
            operator = row.operator("cgmp.safe_state_spawn",icon="ADD", text = "")
            operator.index = rev_index
            operator = row.operator("cgmp.safe_state_remove", icon = "TRASH", text ="")
            operator.index = rev_index

# !SECTION ####################################################################################


CGMP_classes = (
    CGMP_Save_Stack,
    ### operators
    CGMP_OT_SafeState_Add,
    CGMP_OT_SafeState_Remove,
    CGMP_OT_Save_State_Recall,
    CGMP_OT_Safe_State_Spawn,
    # menus
    CGMP_OT_Show_Save_Stack_Menu,
    CGMP_MT_Save_Stack_Menu,
    )