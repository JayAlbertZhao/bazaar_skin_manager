# Offline contract test using the installed game's own Spine parser (no Unity launch).
param(
    [Parameter(Mandatory=$true)][string]$Package,
    [string]$GameDir = "D:\SteamLibrary\steamapps\common\The Bazaar"
)
$ErrorActionPreference = "Stop"
$dll = Join-Path $GameDir "TheBazaar_Data\Managed\spine-csharp.dll"
[void][Reflection.Assembly]::LoadFrom($dll)
$refs = @($dll, "netstandard.dll")
if ($PSVersionTable.PSEdition -eq "Core") { $refs += "System.Console.dll" }
Add-Type -ReferencedAssemblies $refs -TypeDefinition @'
using System;
using System.IO;
using Spine;
public class IdleCheck : TextureLoader {
    public void Load(AtlasPage page, string path) {}
    public void Unload(object texture) {}
    public static void Run(string folder) {
        Atlas atlas;
        using(var input = File.OpenText(Path.Combine(folder, "skeleton.atlas")))
            atlas = new Atlas(input, folder, new IdleCheck());
        var data = new SkeletonJson(atlas).ReadSkeletonData(Path.Combine(folder, "skeleton.json"));
        var skeleton = new Skeleton(data);
        var slot = skeleton.FindSlot("body");
        var mesh = (MeshAttachment)slot.Attachment;
        var idle = data.FindAnimation("idle");
        var vertices = new float[mesh.WorldVerticesLength];
        var initial = new float[vertices.Length];
        float peak = 0, residual = 0;
        for(int i=0; i<=120; i++) {
            float time = idle.Duration * i / 120;
            skeleton.SetToSetupPose();
            idle.Apply(skeleton, 0, time, false, null, 1, MixBlend.Setup, MixDirection.In);
            skeleton.UpdateWorldTransform(Skeleton.Physics.Update);
            mesh.ComputeWorldVertices(slot, vertices);
            if(i==0) Array.Copy(vertices, initial, vertices.Length);
            for(int k=0;k<vertices.Length;k++) {
                var d = Math.Abs(vertices[k] - initial[k]);
                if(float.IsNaN(d) || float.IsInfinity(d)) throw new Exception("Non-finite vertex");
                peak = Math.Max(d, peak);
                if(i==120) residual = Math.Max(d, residual);
            }
            for(int k=0;k<mesh.Triangles.Length;k+=3) {
                int a=2*mesh.Triangles[k], b=2*mesh.Triangles[k+1], c=2*mesh.Triangles[k+2];
                var det=(vertices[b]-vertices[a])*(vertices[c+1]-vertices[a+1])
                       -(vertices[c]-vertices[a])*(vertices[b+1]-vertices[a+1]);
                if(det>=0) throw new Exception("Folded mesh");
            }
        }
        if(peak<=0 || residual>.01 || idle.Duration<=0) throw new Exception("Invalid loop");
        Console.WriteLine("Spine: {0} bones, {1} vertices, {2}s, max delta {3:F3}, seam {4:F5}, UV top={5}/{6}",
            data.Bones.Count,vertices.Length/2,idle.Duration,peak,residual,mesh.UVs[1],mesh.RegionUVs[1]);
    }
}
'@
[IdleCheck]::Run((Resolve-Path -LiteralPath $Package).Path)
