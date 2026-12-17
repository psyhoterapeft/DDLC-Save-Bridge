using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using RenpyParser;
using RenPyParser.VGPrompter.DataHolders;

public static class BridgeRunner
{
    [Serializable] public class Pair { public string key, value; }
    [Serializable] public class Job {
        public int baseline, slot, act, chapter, line, id;
        public string block;
        public Pair[] values;
        public bool guided, choice;
    }
    static Job job;
    static string phase = "menu";
    static float since;
    static RenpyMainBase main;
    static RenpyExecutionContext ctx;
    static FieldInfo wait = typeof(RenpyMainBase).GetField("m_WaitUntilInput",
        BindingFlags.NonPublic | BindingFlags.Instance);
    static object original;
    static int steps;
    static string Root => Path.GetFullPath(Path.Combine(Application.dataPath, "..")).Replace('\\','/');
    public static string Profile() => Root + "/profile";
    static string FileAt(string file) => Root + "/" + file;
    static void Set(string state) {
        phase = state;
        since = Time.realtimeSinceStartup;
        File.WriteAllText(FileAt("status"), state);
    }
    static void Fail(string reason) {
        Time.timeScale = 1;
        if (original != null) wait.SetValue(main, original);
        Set("failed " + reason);
    }
    // Only the local process sees localized lines. No script data is bundled.
    static Dictionary<string,int> readKeys = new Dictionary<string,int>();
    static void Index() {
        using (var file = File.CreateText(FileAt("index.tmp"))) {
            foreach (RenpyBlock b in main.Blocks.GetValues()) {
                for (int i=0; i<b.Contents.Count; i++) {
                    var item = b.Contents[i];
                    if (item is RenpyMenuInput options) {
                        file.WriteLine(String.Join("\t",b.Label,i,options.entries.Count,"@menu",""));
                        continue;
                    }
                    var type = item.GetType();
                    if (type.Name!="RenpyDialogueLine") continue;
                    int id = (int)type.GetProperty("TextID").GetValue(item);
                    var tag = (string)type.GetProperty("Tag").GetValue(item);
                    var parent = (string)type.GetProperty("ParentLabel").GetValue(item);
                    string text;
                    try { text = main.RenpyScript.GetText("",parent,id,false); }
                    catch { continue; }
                    if (String.IsNullOrEmpty(text)) continue;
                    readKeys[b.Label+"\t"+i]=unchecked(parent.GetHashCode()*id);
                    file.WriteLine(String.Join("\t", b.Label, i, id, tag,
                        Convert.ToBase64String(Encoding.UTF8.GetBytes(text))));
                }
            }
        }
        File.Move(FileAt("index.tmp"),FileAt("index"));
        Set("indexed");
    }
    // Build optional exports from the original profile before any accelerated replay.
    // The launcher and unlock system are never exported from this process.
    static void Extras() {
        if (File.Exists(FileAt("read.tsv"))) {
            var field=typeof(RenpyWindowManager).GetField("m_EncounteredDialog",
                BindingFlags.NonPublic|BindingFlags.Instance);
            var seen=(RenpyWindowManager.RenpyEncounteredDialog)field.GetValue(main.windowManager);
            var ids=new HashSet<int>(seen.AllEncountered);
            foreach(var key in File.ReadAllLines(FileAt("read.tsv"))) ids.Add(readKeys[key]);
            if (ids.Count>4) {
                using(var fs=File.Create(FileAt("read.sav")))
                    Renpy.FileSystem.BuildBinaryFormatter().Serialize(fs,ids.ToList());
            }
        }
        if (!File.Exists(FileAt("flags"))) return;
        string flags=File.ReadAllText(FileAt("flags"));
        float[] clear=(float[])ctx.GetVariableObjectAs<float[]>("persistent.clear").Clone();
        if (flags.Length!=clear.Length+2 || job.act!=0)
            throw new InvalidDataException("Profile flags are incompatible");
        for (int i=0;i<clear.Length;i++) if (flags[i]=='1') clear[i]=1;
        ctx.SetVariableObject("persistent.clear",clear);
        if (flags[clear.Length]=='1') ctx.SetVariableFloat("persistent.first_poem",1);
        if (flags[clear.Length+1]=='1') ctx.SetVariableFloat("persistent.first_load",1);
        using(var fs=File.Create(FileAt("flags.sav")))
            main.SavePersistent(fs,Renpy.FileSystem.BuildBinaryFormatter());
    }
    static void Apply() {
        foreach (var p in job.values) {
            switch (p.key) {
            case "poemwinner": ctx.SetVariableObject(p.key,p.value.Split(',')); break;
            case "n_poemappeal": case "s_poemappeal": case "y_poemappeal": case "m_poemappeal":
                ctx.SetVariableObject(p.key,p.value.Split(',').Select(Float).ToArray()); break;
            case "player": case "ch4_name": case "ch4_scene": case "ch1_choice":
            case "ch2_winner": case "unfairto": case "n_name": case "s_name":
            case "y_name": case "m_name": case "nextscene": case "poemopinion":
                ctx.SetVariableString(p.key,p.value); break;
            default:
                if (!p.key.Contains(".") && !p.key.StartsWith("_"))
                    ctx.SetVariableFloat(p.key,Float(p.value));
                break;
            }
        }
    }
    static float Float(string s) => float.Parse(s,System.Globalization.CultureInfo.InvariantCulture);
    static bool AtTarget() {
        var top = ctx.callstack.callstack.Peek();
        if (top.blockName!=job.block || top.SerializeLine!=job.line) return false;
        if (job.choice)
            return top.GetBlock().Contents[job.line] is RenpyMenuInput menu &&
                menu.entries.Count==job.id && main.choiceMenu.gameObject.activeInHierarchy &&
                main.choiceMenu.Selected==null;
        return Renpy.CurrentWhatTextID==job.id;
    }
    static bool Advance() {
        if (phase=="complete" || phase.StartsWith("failed")) return false;
        if (AtTarget()) {
            Time.timeScale=1;
            wait.SetValue(main,original);
            if (phase=="replaying") Set("settling");
            return false;
        }
        var e=ctx.callstack.callstack.Peek();
        if (++steps>2500 || (e.blockName==job.block && e.SerializeLine>job.line)
            || ctx.GetVariableFloat("persistent.playthrough")!=job.act
            || ctx.GetVariableFloat("chapter")!=job.chapter) {
            Fail("route mismatch");
            return false;
        }
        return true;
    }
    static void Begin() {
        var stack=ctx.callstack.callstack;
        var top=stack.Peek();
        if (top.blockName=="after_load" || Renpy.CurrentWhatTextID==-1) return;
        if (ctx.GetVariableFloat("anticheat")!=ctx.GetVariableFloat("persistent.anticheat"))
            throw new InvalidDataException("Profile mismatch");
        if (AtTarget()) { Set("settling"); return; }
        if (job.guided) {
            if (ctx.GetVariableFloat("chapter")!=job.chapter ||
                (top.blockName==job.block && top.SerializeLine>job.line))
                throw new InvalidDataException("Choose an earlier baseline in this chapter");
        } else {
            var start=stack.FirstOrDefault(e=>e.blockName=="start");
            if (start==null || job.act!=0) throw new InvalidDataException("Use guided mode");
            string prefix="ch"+job.chapter+"_";
            string entry=prefix+(job.block.StartsWith(prefix+"end")?"end":"main");
            var list=start.GetBlock().Contents;
            int pos=list.FindIndex(l=>l is RenpyGoTo g && g.IsCall && g.targetLabel==entry);
            if (pos<0) throw new InvalidDataException("No chapter entry");
            while(stack.Peek()!=start) ctx.PopCall();
            ctx.callstack.GotoLine(pos);
            Renpy.HistoryManager.ClearHistoryList();
            Apply();
        }
        original=wait.GetValue(main);
        wait.SetValue(main,new WaitUntil(Advance));
        Set("replaying");
        Time.timeScale=4;
        typeof(RenpyMainBase).GetField("m_QuitToMain",BindingFlags.NonPublic|BindingFlags.Instance).SetValue(main,true);
    }
    static async void Load() {
        Set("loading");
        try {
            if (ctx.GetVariableFloat("persistent.playthrough")!=job.act ||
                !(await Renpy.Saves.Exists(job.baseline)) || await Renpy.Saves.Exists(job.slot))
                throw new InvalidDataException("Check baseline and playthrough");
            Extras();
            ctx.SetVariableFloat("persistent.first_load",1);
            await RenpyScreenManager.Instance.GetScreen<RenpySaveLoadScreen>(RenpyScreenID.LoadScreen).Load(job.baseline);
            Set("loaded");
        } catch(Exception e) { Fail(e.ToString()); }
    }
    static async void Save() {
        Set("saving");
        try {
            if (!AtTarget() || ctx.GetVariableFloat("persistent.playthrough")!=job.act ||
                ctx.GetVariableFloat("chapter")!=job.chapter) throw new InvalidDataException("Position changed");
            Apply();
            if (!(await Renpy.Saves.Save(job.slot)) || !AtTarget()) throw new IOException("Slot write failed");
            Set("verifying");
            if (!(await Renpy.Saves.Load(job.slot))) throw new IOException("Cannot reload generated slot");
            main.GameLoaded();
            Set("checking");
        } catch(Exception e) { Fail(e.ToString()); }
    }
    public static void Tick(RenpyMainBase m) {
        if (phase=="complete" || phase.StartsWith("failed")) return;
        try {
            main=m;
            ctx=m.RenpyScript.executionContext;
            if (ctx==null || ctx.callstack.callstack.Count==0 || Renpy.Saves.Processing) return;
            var age=Time.realtimeSinceStartup-since;
            switch(phase) {
            case "menu":
                if(ctx.callstack.callstack.Peek().blockName=="main_menu") Set("waiting");
                break;
            case "waiting": if(age>1) Index(); break;
            case "indexed":
                if(File.Exists(FileAt("job.tsv"))) {
                    var rows=File.ReadAllLines(FileAt("job.tsv"));
                    var v=rows[0].Split('\t');
                    job=new Job {baseline=int.Parse(v[0]),slot=int.Parse(v[1]),act=int.Parse(v[2]),
                        chapter=int.Parse(v[3]),line=int.Parse(v[4]),id=int.Parse(v[5]),block=v[6],
                        guided=v[7]=="1",choice=v[8]=="1",values=rows.Skip(1).Select(row=>{
                            var pair=row.Split('\t');
                            return new Pair {key=pair[0],value=Encoding.UTF8.GetString(Convert.FromBase64String(pair[1]))};
                        }).ToArray()};
                    Load();
                }
                break;
            case "loaded": if(age>30) Fail("baseline timeout"); else if(age>1) Begin(); break;
            case "checking":
                if(age>1 && AtTarget()) {
                    if (ctx.GetVariableString("player")!=job.values.First(x=>x.key=="player").value)
                        throw new InvalidDataException("Player mismatch");
                    foreach (var pair in job.values) {
                        if (pair.key=="poemwinner" && !ctx.GetVariableObjectAs<string[]>(pair.key).SequenceEqual(pair.value.Split(',')))
                            throw new InvalidDataException("Poem mismatch");
                        if (pair.key.EndsWith("_appeal") && ctx.GetVariableFloat(pair.key)!=Float(pair.value))
                            throw new InvalidDataException("Route mismatch");
                    }
                    Set("complete");
                } else if(age>20) Fail("Reload position mismatch");
                break;
            case "settling": if(age>1.3f) Save(); break;
            case "replaying":
                if(job.choice && AtTarget()) {
                    Time.timeScale=1;
                    wait.SetValue(main,original);
                    Set("settling");
                } else if(age>300) Fail("replay timeout");
                break;
            }
        } catch(Exception e) { Fail(e.ToString()); }
    }
}
