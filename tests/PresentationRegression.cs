// Run the release DLL against small, in-memory fixtures without launching Unity.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.Serialization.Json;
using UnityEngine;

namespace UnityEngine
{
    public class Sprite {}
    public class Texture2D {}
    public struct Vector3 { public float x, y, z; }
    public class Object
    {
        public static bool operator ==(Object a, Object b) { return ReferenceEquals(a, b); }
        public static bool operator !=(Object a, Object b) { return !ReferenceEquals(a, b); }
        public override bool Equals(object other) { return ReferenceEquals(this, other); }
        public override int GetHashCode() { return base.GetHashCode(); }
    }
    public class Transform : Object
    {
        public Vector3 localScale { get; set; }
        public Transform Pivot;
        public Transform Find(string path)
        {
            return path == "EndOfDayScreen Skeleton" ? Pivot : null;
        }
    }
}

namespace BepInEx
{
    public class BaseUnityPlugin {}
    namespace Logging
    {
        public class ManualLogSource
        {
            public void LogInfo(object message) {}
            public void LogWarning(object message) {}
        }
    }
}

class PresentationRegression
{
    class Current { public bool LateCardAudioLoad; }
    class Legacy { public static bool LateCardAudioLoad; }
    class WrongType { public int LateCardAudioLoad = 0; }
    const BindingFlags HiddenStatic = BindingFlags.Static | BindingFlags.NonPublic;
    static Assembly runtime;

    static Type RuntimeType(string name)
    {
        return runtime.GetType("BazaarSkinManager.TheBazaar." + name, true);
    }

    static void Require(bool ok, string what)
    {
        if (!ok) throw new Exception(what);
    }

    static void VerifyAudioField()
    {
        MethodInfo field = RuntimeType("RuntimeAudioReplacement")
            .GetMethod("ReadBooleanField", HiddenStatic);
        Func<object, bool> read = owner =>
            (bool)field.Invoke(null, new object[] {owner, "LateCardAudioLoad"});
        Require(read(new Current {LateCardAudioLoad = true}) && !read(new Current()),
            "Per-instance voice state leaked");
        Legacy.LateCardAudioLoad = true;
        Require(read(new Legacy()), "Static voice state not read");
        Legacy.LateCardAudioLoad = false;
        Require(!read(new Legacy()), "Static voice state cached");
        foreach (object bad in new object[] {new WrongType(), new object()})
        {
            try
            {
                read(bad);
                throw new Exception("Unknown VO layout accepted");
            }
            catch (TargetInvocationException ex)
            {
                if (!(ex.InnerException is MissingFieldException)) throw;
            }
        }
    }

    static void VerifyDayBegin(string manifest)
    {
        RuntimeType("Plugin").GetField("Log", HiddenStatic)
            .SetValue(null, new BepInEx.Logging.ManualLogSource());
        object data;
        using (var stream = File.OpenRead(manifest))
        {
            data = new DataContractJsonSerializer(RuntimeType("ModPackManifest")).ReadObject(stream);
        }
        object pack = RuntimeType("RuntimePack")
            .GetConstructors(BindingFlags.NonPublic | BindingFlags.Instance)[0]
            .Invoke(new object[] {data, "", null, new Dictionary<string, Sprite>()});
        object target = data.GetType().GetField("Target").GetValue(data);
        object anim = data.GetType().GetField("Animation").GetValue(data);
        var align = RuntimeType("SkinEditPresentationPrefabPatch")
            .GetMethod("AlignNativeDayBegin", HiddenStatic);
        // Build 27551845: local PvP faces negative X, the Day Begin pivot positive X.
        var day = new Vector3 {x = 0.27396655f, y = 0.27396655f, z = 1f};
        var root = new Transform {Pivot = new Transform {localScale = day}};
        Action<string> call = name => align.Invoke(null, new object[] {root, name, pack});
        call("PvpScreen");
        Require(root.Pivot.localScale.Equals(day), "PvP changed");
        for (int i = 0; i < 2; i++)
        {
            call("EndOfDayScreen");
            Vector3 v = root.Pivot.localScale;
            Require(v.x == -day.x && v.y == day.y && v.z == day.z,
                "Day Begin orientation, size or idempotence");
        }
        root.Pivot.localScale = day;
        var skin = target.GetType().GetField("Skin");
        skin.SetValue(target, "Skin_VAN_01/A");
        call("EndOfDayScreen");
        Require(root.Pivot.localScale.Equals(day), "Vanessa changed");
        skin.SetValue(target, "Skin_MAK_01/A");
        var ready = anim.GetType().GetField("RuntimeReady");
        ready.SetValue(anim, false);
        call("EndOfDayScreen");
        Require(root.Pivot.localScale.Equals(day), "Inactive animation changed");
        ready.SetValue(anim, true);
        anim.GetType().GetField("SuppressVisualSlots").SetValue(anim, new List<string>());
        call("EndOfDayScreen");
        Require(root.Pivot.localScale.Equals(day), "Overlay changed");
        data.GetType().GetField("Animation").SetValue(data, null);
        call("EndOfDayScreen");
        Require(root.Pivot.localScale.Equals(day), "Static pack changed");
    }

    static void Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += (sender, e) =>
            e.Name.StartsWith("UnityEngine") || e.Name.StartsWith("BepInEx,")
                ? typeof(PresentationRegression).Assembly : null;
        runtime = Assembly.LoadFrom(args[0]);
        VerifyAudioField();
        VerifyDayBegin(args[1]);
    }
}
