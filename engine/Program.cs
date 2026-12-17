// Operates solely on a disposable working copy made by the Python front end.
using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;

var root = Path.GetFullPath(args.Single());
if (!File.Exists(Path.Combine(root, ".bridge-copy"))) throw new InvalidOperationException();
var dir = Directory.GetDirectories(root, "*_Data").Single() + "/Managed/";
var resolver = new DefaultAssemblyResolver();
resolver.AddSearchDirectory(dir);
ModuleDefinition Read(string name) => ModuleDefinition.ReadModule(dir + name + ".dll",
    new ReaderParameters { AssemblyResolver = resolver, InMemory = true });

void Require(string name, string hash) {
    var bytes = File.ReadAllBytes(dir + name + ".dll");
    if (Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant() != hash)
        throw new InvalidDataException("Unknown Plus build: " + name);
}
Require("DDLC","54cdea1a874b29a0d4e29f2fc7c6dc888f806e6cdde385a022abcfae08077122");
Require("UnityPS","56f2daf25b54cd6b0e0881a32fe1a100d738c97bacfd88e2523be7098dd8f7c3");

var core = Read("DDLC");
var probe = Read("BridgeRunner").GetType("BridgeRunner");
var platform = Read("UnityPS");
var path = platform.GetType("UnityPS.Platform.DesktopFileSystem").Methods.Single(m => m.Name=="get_PersistentDataPath");
path.Body.Instructions.Clear();
var il = path.Body.GetILProcessor();
il.Emit(OpCodes.Call, platform.ImportReference(probe.Methods.Single(m=>m.Name=="Profile")));
il.Emit(OpCodes.Ret);
platform.Write(dir+"UnityPS.dll");

// Prevent the rehearsal from reporting any platform achievements or stats.
var provider = core.Types.Single(t=>t.Name=="SteamUnitySocialAchievementProvider");
foreach (var m in provider.Methods.Where(m=>m.Name is "Progressed" or "ResetAll" || m.IsConstructor)) {
    m.Body.Instructions.Clear();
    m.Body.ExceptionHandlers.Clear();
    var body = m.Body.GetILProcessor();
    if (m.IsConstructor) {
        body.Emit(OpCodes.Ldarg_0);
        body.Emit(OpCodes.Call, core.ImportReference(provider.BaseType.Resolve().Methods.First(x=>x.IsConstructor&&!x.HasParameters)));
    }
    body.Emit(OpCodes.Ret);
}
var update = core.GetType("RenpyMainBase").Methods.Single(m=>m.Name=="Update").Body;
il = update.GetILProcessor();
var head = update.Instructions.First();
il.InsertBefore(head, il.Create(OpCodes.Ldarg_0));
il.InsertBefore(head, il.Create(OpCodes.Call, core.ImportReference(probe.Methods.Single(m=>m.Name=="Tick"))));

// A scratch profile must never connect to the live Steam session, including
// through Proton's steamclient bridge. No changes are made to the installation.
var steam=Read("com.rlabrecque.steamworks.net");
var awake=steam.GetType("SteamManager").Methods.Single(m=>m.Name=="Awake");
awake.Body.Instructions.Clear();
awake.Body.ExceptionHandlers.Clear();
awake.Body.GetILProcessor().Emit(OpCodes.Ret);
steam.Write(dir+"com.rlabrecque.steamworks.net.dll");
foreach(var t in core.Types)
foreach(var m in t.Methods.Where(x=>x.HasBody && x.ReturnType.Name=="Boolean" &&
    x.Body.Instructions.Any(i=>i.Operand is MethodReference r && r.Name=="IsSteamRunningOnSteamDeck"))) {
    m.Body.Instructions.Clear();
    m.Body.ExceptionHandlers.Clear();
    m.Body.GetILProcessor().Emit(OpCodes.Ldc_I4_0);
    m.Body.GetILProcessor().Emit(OpCodes.Ret);
}
core.Write(dir+"DDLC.dll");
