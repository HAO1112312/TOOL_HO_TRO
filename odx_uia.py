"""Native accessibility actions for background Odx Ready and capture controls.

Managed UIA actions may activate or stall on WPF controls. Native legacy actions
keep their background state. The interop declarations follow UIAutomationClient.h;
Reserved methods intentionally retain unused COM vtable slots and are never
called. No COM packages or installed Python extensions are required.
"""

LEGACY_READY_SOURCE = r"""
using System;
using System.Runtime.InteropServices;
[ComImport,Guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface ILegacyReadyAutomation { [PreserveSig] int Reserved0();
[PreserveSig] int Reserved1();
[PreserveSig] int Reserved2();
[PreserveSig] int ElementFromHandle(IntPtr h, out ILegacyReadyElement e);
[PreserveSig] int Reserved4();
[PreserveSig] int Reserved5();
[PreserveSig] int Reserved6();
[PreserveSig] int Reserved7();
[PreserveSig] int Reserved8();
[PreserveSig] int Reserved9();
[PreserveSig] int Reserved10();
[PreserveSig] int Reserved11();
[PreserveSig] int Reserved12();
[PreserveSig] int Reserved13();
[PreserveSig] int Reserved14();
[PreserveSig] int Reserved15();
[PreserveSig] int Reserved16();
[PreserveSig] int Reserved17();
[PreserveSig] int Reserved18();
[PreserveSig] int Reserved19();
[PreserveSig] int CreatePropertyCondition(int p,[MarshalAs(UnmanagedType.Struct)]object v,out IntPtr c); }
[ComImport,Guid("d22108aa-8ac5-49a5-837b-37bbb3d7591e"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface ILegacyReadyElement { [PreserveSig] int Reserved0();
[PreserveSig] int GetRuntimeId([MarshalAs(UnmanagedType.SafeArray,SafeArraySubType=VarEnum.VT_I4)]out int[] id);
[PreserveSig] int FindFirst(int scope,IntPtr cond,out ILegacyReadyElement e);
[PreserveSig] int Reserved3();
[PreserveSig] int Reserved4();
[PreserveSig] int Reserved5();
[PreserveSig] int Reserved6();
[PreserveSig] int GetCurrentPropertyValue(int p,[MarshalAs(UnmanagedType.Struct)]out object v);
[PreserveSig] int Reserved8();
[PreserveSig] int Reserved9();
[PreserveSig] int Reserved10();
[PreserveSig] int Reserved11();
[PreserveSig] int Reserved12();
[PreserveSig] int GetCurrentPattern(int p,[MarshalAs(UnmanagedType.IUnknown)]out object v); }
[ComImport,Guid("828055ad-355b-4435-86d5-3b51c14a9b1b"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface ILegacyReadyPattern { [PreserveSig]int Select(int flags); [PreserveSig]int DoDefaultAction(); }
public static class OdxLegacyReady {
    static void Check(int h) { Marshal.ThrowExceptionForHR(h); }
    static object Property(ILegacyReadyElement e,int id) {object v; Check(e.GetCurrentPropertyValue(id,out v));return v;}
    static void Release(object o) {if(o!=null && Marshal.IsComObject(o)) Marshal.FinalReleaseComObject(o);}
    public static void Invoke(long hwnd,int pid,string id,string label,int[] runtimeId) {
        object clientObject=null,pattern=null;ILegacyReadyElement window=null,button=null;IntPtr condition=IntPtr.Zero;
        try {
            clientObject=Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("ff48dba4-60ef-4201-aa87-54103eef594e")));
            var client=(ILegacyReadyAutomation)clientObject;
            Check(client.ElementFromHandle(new IntPtr(hwnd),out window));
            if(Convert.ToInt32(Property(window,30002))!=pid || !String.Equals(Convert.ToString(Property(window,30005)),"Odx Capture",StringComparison.Ordinal))
                throw new InvalidOperationException("Managed Odx identity changed.");
            Check(client.CreatePropertyCondition(String.IsNullOrEmpty(id)?30005:30011,String.IsNullOrEmpty(id)?label:id,out condition));
            Check(window.FindFirst(4,condition,out button));
            if(button==null)throw new InvalidOperationException("Ready control is unavailable.");
            int[] actual;Check(button.GetRuntimeId(out actual));
            if(runtimeId==null || actual==null || runtimeId.Length!=actual.Length)throw new InvalidOperationException("Ready identity changed.");
            for(int i=0;i<actual.Length;i++)if(actual[i]!=runtimeId[i])throw new InvalidOperationException("Ready identity changed.");
            if(Convert.ToInt32(Property(button,30002))!=pid || Convert.ToInt32(Property(button,30003))!=50000 ||
                !String.Equals(Convert.ToString(Property(button,30005)),label,StringComparison.Ordinal) || !Convert.ToBoolean(Property(button,30010)))
                throw new InvalidOperationException("Ready state changed.");
            Check(button.GetCurrentPattern(10018,out pattern));
            if(pattern==null)throw new InvalidOperationException("Background Ready action is unavailable.");
            Check(((ILegacyReadyPattern)pattern).DoDefaultAction());
        } finally {
            Release(pattern);Release(button);Release(window);Release(clientObject);
            if(condition!=IntPtr.Zero) Marshal.Release(condition);
        }
    }
}

"""


def ready_action_preamble():
    """Compile the checked helper only in a worker which will set Ready."""
    return ("if (-not ('OdxLegacyReady' -as [type])) {\n"
            "Add-Type -TypeDefinition @'\n" + LEGACY_READY_SOURCE + "\n'@\n}\n")


def capture_action_preamble():
    """Use native COM patterns; managed WPF actions can activate hidden Odx.

    Interface GUIDs and vtable slots follow the Windows SDK UIAutomationClient.h.
    Each action rechecks the exact owned window and control runtime identity.
    """
    interfaces = r'''
[ComImport,Guid("c690fdb2-27a8-423c-812d-429773c9084e"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IGameItemContainer {
    [PreserveSig]int FindItemByProperty(ILegacyReadyElement start,int property,
        [MarshalAs(UnmanagedType.Struct)]object value,out ILegacyReadyElement found);
}
[ComImport,Guid("619be086-1f4e-4ee4-bafa-210128738730"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IGameExpand {
    [PreserveSig]int Expand();
    [PreserveSig]int Collapse();
    [PreserveSig]int GetCurrentState(out int state);
}
[ComImport,Guid("6ba3d7a6-04cf-4f11-8793-a8d1cde9969f"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IGameVirtualizedItem { [PreserveSig]int Realize(); }
[ComImport,Guid("94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IGameToggle {
    [PreserveSig]int Toggle();
    [PreserveSig]int GetCurrentState(out int state);
}
'''
    methods = r'''
    static ILegacyReadyElement CaptureControl(ILegacyReadyAutomation client,long hwnd,int pid,
        string id,int type,int[] runtimeId,out ILegacyReadyElement window) {
        Check(client.ElementFromHandle(new IntPtr(hwnd),out window));
        if(Convert.ToInt32(Property(window,30002))!=pid ||
           !String.Equals(Convert.ToString(Property(window,30005)),"Odx Capture",StringComparison.Ordinal))
            throw new InvalidOperationException("ODX_WINDOW_CHANGED");
        IntPtr condition=IntPtr.Zero;ILegacyReadyElement control=null;
        try {
            Check(client.CreatePropertyCondition(30011,id,out condition));
            Check(window.FindFirst(4,condition,out control));
            if(control==null)throw new InvalidOperationException("GAME_UI_LOADING");
            int[] actual;Check(control.GetRuntimeId(out actual));
            if(runtimeId==null || actual==null || runtimeId.Length!=actual.Length)
                throw new InvalidOperationException("GAME_SELECTION_CHANGED");
            for(int i=0;i<actual.Length;i++)if(actual[i]!=runtimeId[i])
                throw new InvalidOperationException("GAME_SELECTION_CHANGED");
            if(Convert.ToInt32(Property(control,30002))!=pid || Convert.ToInt32(Property(control,30003))!=type ||
               !Convert.ToBoolean(Property(control,30010)))throw new InvalidOperationException("GAME_CAPTURE_LOCKED");
            return control;
        } catch {Release(control);throw;}
        finally {if(condition!=IntPtr.Zero)Marshal.Release(condition);}
    }
    public static void CaptureSelect(long hwnd,int pid,string id,int[] runtimeId,string name) {
        object clientObject=null,container=null,pattern=null,virtualized=null,expander=null,closePattern=null;
        bool wasCollapsed=false;
        ILegacyReadyElement window=null,box=null,item=null,duplicate=null;
        try {
            clientObject=Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("ff48dba4-60ef-4201-aa87-54103eef594e")));
            var client=(ILegacyReadyAutomation)clientObject;
            box=CaptureControl(client,hwnd,pid,id,50003,runtimeId,out window);
            Check(box.GetCurrentPattern(10005,out expander));
            int expandedState;Check(((IGameExpand)expander).GetCurrentState(out expandedState));
            wasCollapsed=expandedState==0;
            Check(box.GetCurrentPattern(10019,out container));
            if(container==null)throw new InvalidOperationException("GAME_UI_LOADING");
            Check(((IGameItemContainer)container).FindItemByProperty(null,30005,name,out item));
            if(item==null)throw new InvalidOperationException("GAME_SOURCE_UNAVAILABLE");
            Check(((IGameItemContainer)container).FindItemByProperty(item,30005,name,out duplicate));
            if(duplicate!=null)throw new InvalidOperationException("GAME_AMBIGUOUS_SOURCE");
            int status=item.GetCurrentPattern(10020,out virtualized);
            if(status>=0 && virtualized!=null)Check(((IGameVirtualizedItem)virtualized).Realize());
            Check(item.GetCurrentPattern(10018,out pattern));
            Check(((ILegacyReadyPattern)pattern).Select(2));
        } finally {
            if(wasCollapsed && expander!=null) {
                int state;
                if(((IGameExpand)expander).GetCurrentState(out state)>=0 && state!=0)
                    if(box.GetCurrentPattern(10018,out closePattern)>=0 && closePattern!=null)
                        ((ILegacyReadyPattern)closePattern).DoDefaultAction();
            }
            Release(closePattern);Release(expander);
            Release(virtualized);Release(pattern);Release(duplicate);Release(item);Release(container);
            Release(box);Release(window);Release(clientObject);
        }
    }
    public static void CaptureAudio(long hwnd,int pid,int[] runtimeId,bool wanted) {
        object clientObject=null,pattern=null,legacy=null;ILegacyReadyElement window=null,box=null;
        try {
            clientObject=Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("ff48dba4-60ef-4201-aa87-54103eef594e")));
            var client=(ILegacyReadyAutomation)clientObject;
            box=CaptureControl(client,hwnd,pid,"AudioBox",50002,runtimeId,out window);
            Check(box.GetCurrentPattern(10015,out pattern));
            var toggle=(IGameToggle)pattern;int state;Check(toggle.GetCurrentState(out state));
            if((state==1)!=wanted) {
                Check(box.GetCurrentPattern(10018,out legacy));
                Check(((ILegacyReadyPattern)legacy).DoDefaultAction());
            }
        } finally {Release(legacy);Release(pattern);Release(box);Release(window);Release(clientObject);}
    }
'''
    source = LEGACY_READY_SOURCE.replace("public static class OdxLegacyReady", interfaces + "\npublic static class OdxLegacyReady")
    index = source.rfind("}")
    source = source[:index] + methods + source[index:]
    return "if (-not ('OdxLegacyReady' -as [type])) {\nAdd-Type -TypeDefinition @'\n" + source + "\n'@\n}\n"
