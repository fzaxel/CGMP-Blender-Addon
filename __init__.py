# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTIBILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

import bpy

from .Operators import CGMP_Asset, CGMP_Utility, CGMP_Save_Stack


bl_info = {
    "name": "CG_Modeling_Pipeline",
    "author": "Alex S",
    "description": "Workflow for game ready assets.",
    "blender": (3, 6, 5),
    "version": (0, 1, 0),
    "location": "View3D > Sidebar > CGMP Tools",
    "category": "Custom",
}


# SECTION asset menus here ####################################################################
class MainPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "CGMP Tools"
    bl_context = "objectmode"


class CGMP_PT_Utility_Panel(MainPanel, bpy.types.Panel):
    bl_label = "CGMP Utility Panel"
    bl_idname = "OBJECT_PT_CGMP_Utility"

    @classmethod
    def poll(self, context):
        return True

    def draw(self, context):
        layout = self.layout
        layout.menu_contents("CGMP_MT_Utility")
    
class CGMP_PT_Panel(MainPanel, bpy.types.Panel):
    bl_label = "CGMP Panel"
    bl_idname = "OBJECT_PT_CGMP"

    @classmethod
    def poll(self, context):
        return True

    def draw(self, context):
        layout = self.layout
        layout.menu_contents("CGMP_MT_Asset_Menu")
        layout.menu_contents("CGMP_MT_Save_Stack_Menu")

class CGMP_PieMenu(bpy.types.Menu):
    bl_label = "My Custom Pie Menu"
    bl_idname = "OBJECT_MT_cgmp_pie"

    def draw(self, context: bpy.types.Context):
        pie = self.layout.menu_pie()
        pie.operator("object.cgmp_show_proxy_menu")
        pie.operator("object.cgmp_show_assetcoll_menu")
        pie.operator("object.cgmp_show_savestack_menu")
        pie.operator("object.cgmp_show_utility_menu")


class CGMP_OT_Pie_Menu(bpy.types.Operator):
    bl_label = "CGMP Pie Menu"
    bl_idname = "object.cgmp_pie_menu"

    @classmethod    
    def poll(self, context: bpy.types.Context):
        return True

    def execute(self, context):  
        bpy.ops.wm.call_menu_pie(name=CGMP_PieMenu.bl_idname)
        return {'FINISHED'}


# !SECTION ####################################################################################
# SECTION register classes & properties #######################################################

ui_classes = (
    CGMP_PT_Utility_Panel,
    CGMP_PT_Panel,
    CGMP_PieMenu,
    CGMP_OT_Pie_Menu,
) #need to be registered after operators
classes = (
    CGMP_Utility.CGMP_classes
    + CGMP_Asset.CGMP_classes
    + CGMP_Save_Stack.CGMP_classes
    + ui_classes
)
modules = (
    CGMP_Utility,
    CGMP_Asset,
    CGMP_Save_Stack,
)

def register():

    for cls in classes:
        bpy.utils.register_class(cls)
    for mod in modules:
        mod.registerPropGroups()
    bpy.app.handlers.depsgraph_update_pre.append(CGMP_Asset.depsgraph_pre_handler)
    # bpy.app.handlers.depsgraph_update_post.append(CGMP_Asset.depsgraph_post_handler)
    # bpy.app.handlers.load_post.append(CGMP_Asset.load_handler) # to launch modal operator on startup


def unregister():
   
    if CGMP_Asset.depsgraph_pre_handler in bpy.app.handlers.depsgraph_update_pre:
        bpy.app.handlers.depsgraph_update_pre.remove(CGMP_Asset.depsgraph_pre_handler)
        # bpy.app.handlers.depsgraph_update_post.remove(CGMP_Asset.depsgraph_post_handler)
    # bpy.app.handlers.load_post.remove(CGMP_Asset.load_handler) # to launch modal operator on startup

    
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    for mod in modules:
        mod.unregisterPropGroups()


# !SECTION ####################################################################################