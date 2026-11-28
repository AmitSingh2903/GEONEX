"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  BarChart3, Database, FlaskConical, Globe2, LayoutDashboard,
  Moon, Search, ShieldCheck, Sprout, Sun, TerminalSquare
} from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

maplibregl.setWorkerUrl("/maplibre-gl-worker.mjs");

const RECORDED_DEMO = process.env.NEXT_PUBLIC_GEONEX_MODE === "recorded-demo";
const API = RECORDED_DEMO ? "" : process.env.NEXT_PUBLIC_GEONEX_API || process.env.NEXT_PUBLIC_VERITAS_API || "http://127.0.0.1:8000";
async function fetchJson(url: string) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText} for ${url}`);
  return response.json();
}
const tabs = [
  ["overview", "Field", LayoutDashboard],
  ["playground", "Playground", TerminalSquare],
  ["data", "Places", Globe2],
  ["benchmark", "Benchmark", Database],
  ["experiments", "Runs", FlaskConical],
  ["errors", "Errors", BarChart3],
  ["findings", "Research", ShieldCheck],
] as const;

type Tab = typeof tabs[number][0];

export default function Home() {
  const [tab, setTab] = useState<Tab>("overview");
  const [dark, setDark] = useState(true);
  const [dataset, setDataset] = useState<any>(null);
  const [benchmarkMeta, setBenchmarkMeta] = useState<any>(null);
  const [analytics, setAnalytics] = useState<any>(null);
  const [controlAnalytics, setControlAnalytics] = useState<any>(null);
  const [heldoutAnalytics, setHeldoutAnalytics] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [backendError, setBackendError] = useState("");
  const [jobs, setJobs] = useState<any[]>([]);
  const [recordedCases, setRecordedCases] = useState<any[]>([]);

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }, [dark]);

  useEffect(() => {
    let active = true;
    if (RECORDED_DEMO) {
      fetchJson("/demo/summary.json").then(snapshot => {
        if (!active) return;
        setDataset(snapshot.dataset);
        setBenchmarkMeta(snapshot.benchmarkMeta);
        setAnalytics(snapshot.analytics);
        setControlAnalytics(snapshot.controlAnalytics);
        setHeldoutAnalytics(snapshot.heldoutAnalytics);
        setJobs(snapshot.jobs || []);
        setRecordedCases(snapshot.recordedCases || []);
      }).catch(error => {
        if (active) setBackendError(`Recorded demo data failed to load: ${error instanceof Error ? error.message : String(error)}`);
      });
      return () => { active = false; };
    }
    Promise.all([
      fetchJson(`${API}/api/datasets/summary`),
      fetchJson(`${API}/api/benchmark/summary`),
      fetchJson(`${API}/api/experiments`),
      fetchJson(`${API}/api/analytics/heldout`),
    ]).then(async ([d, b, jobResponse, heldout]) => {
      if (!active) return;
      setDataset(d); setBenchmarkMeta(b);
      setHeldoutAnalytics(heldout);
      const jobs = jobResponse.items || [];
      const primary = jobs.find((job: any) => job.spec?.run_kind === "stratified_development_pilot"
        && job.status === "completed");
      if (!primary) return;
      const report = await fetchJson(`${API}/api/analytics/summary?job=${encodeURIComponent(primary.id)}`);
      if (!active) return;
      setAnalytics(report);
      const questionIds = [...(primary.spec.question_ids || [])].sort();
      const control = jobs.find((job: any) => job.spec?.run_kind === "deterministic_tool_only_control"
        && job.status === "completed"
        && JSON.stringify([...(job.spec.question_ids || [])].sort()) === JSON.stringify(questionIds)
        && JSON.stringify(job.spec.protocol?.settings) === JSON.stringify(primary.spec.protocol?.settings));
      if (control) {
        const controlReport = await fetchJson(`${API}/api/analytics/summary?job=${encodeURIComponent(control.id)}`);
        if (active) setControlAnalytics(controlReport);
      }
    }).catch(error => {
      if (active) setBackendError(`Research API request failed: ${error instanceof Error ? error.message : String(error)}`);
    });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (RECORDED_DEMO) return;
    let active=true;
    const check=()=>fetch(`${API}/api/health`).then(r=>r.ok?r.json():null).then(h=>{if(active)setHealth(h);}).catch(()=>{if(active)setHealth(null);});
    void check();
    const timer=setInterval(()=>void check(),5000);
    return()=>{active=false;clearInterval(timer);};
  }, []);

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brandmark"><Sprout size={23}/></div><div><b>GEONEX</b><small>Geospatial research</small></div></div>
        <nav aria-label="Main navigation">
          {tabs.map(([id, label, Icon]) => (
            <button key={id} className={tab === id ? "nav active" : "nav"} onClick={() => setTab(id)}>
              <Icon size={18}/><span>{label}</span>
            </button>
          ))}
        </nav>
        <button className="theme" aria-label={dark ? "Light mode" : "Dark mode"} aria-pressed={!dark} onClick={() => setDark(v => !v)}>{dark ? <Sun size={17}/> : <Moon size={17}/>}<span>{dark ? "Light mode" : "Dark mode"}</span></button>
      </aside>
      <section className="content">
        <header className="topbar">
          <div><small>GEONEX / FIELD NOTES</small><h1>{tabs.find(t => t[0] === tab)?.[1]}</h1></div>
          <div className={`health ${RECORDED_DEMO ? "online" : health?.lm_studio?.status === "available" ? "online" : ""}`}><i/>{RECORDED_DEMO ? "Recorded demo · offline" : `LM Studio: ${health?.lm_studio?.status || "checking"}`}</div>
        </header>
        {RECORDED_DEMO && <div className="demo-banner">Recorded research data · model responses are saved examples, not live inference.</div>}
        {backendError && <div className="api-error" role="alert">{backendError}</div>}
        {tab === "overview" && <Overview dataset={dataset} benchmarkMeta={benchmarkMeta} analytics={analytics} controlAnalytics={controlAnalytics} heldoutAnalytics={heldoutAnalytics} onExplore={() => setTab("playground")}/>}
        {tab === "playground" && <Playground demo={RECORDED_DEMO} recordedCases={recordedCases}/>}
        {tab === "data" && <DataExplorer dark={dark} demo={RECORDED_DEMO}/>}
        {tab === "benchmark" && <BenchmarkExplorer demo={RECORDED_DEMO}/>}
        {tab === "experiments" && <ExperimentLab demo={RECORDED_DEMO} recordedJobs={jobs}/>}
        {tab === "errors" && <ErrorAnalysis analytics={analytics}/>}
        {tab === "findings" && <Findings analytics={analytics} heldoutAnalytics={heldoutAnalytics}/>}
      </section>
    </main>
  );
}

function Overview({ dataset, benchmarkMeta, analytics, controlAnalytics, heldoutAnalytics, onExplore }: any) {
  const cityCount = dataset?.layers?.cities?.total_cities;
  const countryCount = dataset?.layers?.countries?.total_boundary_features;
  const data = (analytics?.summary || []).map((row:any) => ({...row, accuracy:row.accuracy?.rate}));
  const questionCount = analytics?.summary?.find((row:any) => row.configuration === "baseline")?.observations;
  return (
    <div className="page">
      <section className="hero">
        <div className="hero-guides" aria-hidden="true"><i/><i/><i/></div>
        <div className="hero-copy"><span className="eyebrow">GEOGRAPHIC INTELLIGENCE · RESEARCH EDITION</span><h2>Grounded knowledge.<br/><em>Living geography.</em></h2><p>Explore spatial answers anchored to real places, reproducible methods, and reference data.</p><button className="hero-action" onClick={onExplore}>Explore the playground <span aria-hidden="true">↗</span></button></div>
        <div className="hero-orbit" aria-hidden="true"><span className="orbit orbit-one"/><span className="orbit orbit-two"/><span className="orbit-core"><Globe2 size={54} strokeWidth={1}/></span><span className="hero-ghost">GEONEX</span><span className="orbit-caption">WGS84 · NATURAL EARTH</span></div>
        <div className="status-card"><small>STORED DEVELOPMENT RUN</small><strong>{analytics?.status === "completed" ? "Complete" : analytics?.status || "Waiting"}</strong><span>{analytics?.completed ? `${analytics.completed} / ${analytics.total} observations` : "Run data unavailable"}</span><small className="run-id">{analytics?.job_id ? `RUN ${analytics.job_id.slice(0, 8).toUpperCase()}` : "NO RUN SELECTED"}</small></div>
      </section>
      <div className="metrics">
        <Metric label="Populated places" value={cityCount?.toLocaleString() || "—"} detail="Natural Earth · 1:10m"/>
        <Metric label="Boundary records" value={countryCount?.toLocaleString() || "—"} detail="Admin-0 features"/>
        <Metric label="Benchmark questions" value={benchmarkMeta?.total?.toLocaleString() || "—"} detail={`${benchmarkMeta?.split_counts?.development ?? "—"} development · ${benchmarkMeta?.split_counts?.evaluation ?? "—"} held out`}/>
        <Metric label="Countries represented" value={benchmarkMeta?.countries?.toLocaleString() || "—"} detail="Source labels"/>
      </div>
      <div className="grid2">
        <section className="panel"><div className="panel-title"><div><span className="eyebrow">OBSERVED PERFORMANCE</span><h3>Answer accuracy</h3></div><span>Stored results only</span></div>
          {data.length ? <div className="chart"><ResponsiveContainer width="100%" height={245}><BarChart data={data} margin={{top:12,right:8,left:0,bottom:4}}><CartesianGrid strokeDasharray="3 3" stroke="var(--paper-line)"/><XAxis dataKey="configuration" tick={{fill:"var(--paper-muted)",fontSize:11}} axisLine={false} tickLine={false}/><YAxis domain={[0,1]} tickFormatter={(v)=>`${Math.round(v*100)}%`} tick={{fill:"var(--paper-muted)",fontSize:11}} axisLine={false} tickLine={false}/><Tooltip formatter={(value:any)=>[`${Math.round(Number(value)*100)}%`,"Confirmed correct"]}/><Bar dataKey="accuracy" fill="#728c5c" radius={[7,7,0,0]} maxBarSize={54}/></BarChart></ResponsiveContainer></div> : <Empty text="No completed development pilot is available in this results store."/>}
        </section>
        <section className="panel methods-panel"><div className="panel-title"><div><span className="eyebrow">THE COMPARISON</span><h3>Three ways to answer</h3></div></div>
          <Config name="01 · Standalone" text="Model answer without geographical references."/>
          <Config name="02 · Context" text="Same model, with retrieved Natural Earth records."/>
          <Config name="03 · Spatial tools" text="Validated operation, deterministic WGS84 result, concise formulation."/>
        </section>
      </div>
      <ResearchSnapshot analytics={analytics} controlAnalytics={controlAnalytics}/>
      <HeldoutSnapshot analytics={heldoutAnalytics}/>
      <p className="method-note">Development pilot · n={questionCount ?? "—"} shared questions · 95% Wilson intervals · unresolved responses remain separate from scorable accuracy. Held-out results are reported separately and were not used for tuning.</p>
    </div>
  );
}

function ResearchSnapshot({analytics, controlAnalytics}:any) {
  const rows=analytics?.summary||[];
  const controls=controlAnalytics?.summary||[];
  const labels:any={baseline:"Standalone",context_grounded:"Context",spatial_grounded:"Spatial tools",tool_only:"Tool-only control"};
  const latency=analytics?.latency||{};
  const tokens=analytics?.tokens||{};
  return <section className="snapshot panel">
    <div className="panel-title"><div><span className="eyebrow">PRESERVED PILOT RESULTS</span><h3>Development evidence</h3></div><span>{analytics?.job_id?`Run ${analytics.job_id.slice(0,8)}`:"No completed run"}</span></div>
    {!rows.length?<Empty text="No completed primary run is available in this results store."/>:<div className="result-grid">
      {[...rows,...controls].map((row:any)=>{
        const mode=row.configuration, interval=row.accuracy?.["95_ci_wilson"];
        const latencyRow=latency[mode]||controlAnalytics?.latency?.[mode];
        const tokenTotal=tokens[mode]?.total_tokens?.sum;
        return <article className="result-card" key={`${controlAnalytics?.job_id||analytics?.job_id}-${mode}`}>
          <span className="result-index">{mode==="tool_only"?"CONTROL":`0${rows.findIndex((x:any)=>x.configuration===mode)+1}`}</span>
          <h4>{labels[mode]||mode}</h4>
          <strong className="result-rate">{row.accuracy?.rate==null?"—":`${(row.accuracy.rate*100).toFixed(1)}%`}</strong>
          <p>{row.accuracy?.numerator??0} / {row.accuracy?.denominator??0} confirmed correct</p>
          {interval&&<small>95% Wilson · {(interval[0]*100).toFixed(1)}–{(interval[1]*100).toFixed(1)}%</small>}
          <div className="result-meta"><span>Mean latency</span><b>{latencyRow?`${latencyRow.mean_s.toFixed(2)} s`:"—"}</b></div>
          <div className="result-meta"><span>Median · P95</span><b>{latencyRow?`${latencyRow.median_s.toFixed(2)} · ${latencyRow.p95_s.toFixed(2)} s`:"—"}</b></div>
          <div className="result-meta"><span>Model tokens</span><b>{tokenTotal==null?"—":tokenTotal.toLocaleString()}</b></div>
          <div className="result-meta"><span>Manual review</span><b>{row.manual_review??0}</b></div>
        </article>;
      })}
    </div>}
    <div className="snapshot-footnote">Tool-only uses no LLM. Spatial grounding costs additional calls/tokens. Pilot results are descriptive, not generalizable.</div>
  </section>;
}

function HeldoutSnapshot({analytics}:any) {
  if (!analytics) return null;
  const rows=analytics.summary||[];
  const modes=["baseline","context_grounded","spatial_grounded"] as const;
  const labels:Record<string,string>={baseline:"Standalone",context_grounded:"Context-grounded",spatial_grounded:"Spatial-grounded"};
  const latency=analytics.latency||{};
  const tokens=analytics.tokens||{};
  const metrics=analytics.metrics||{};
  const categories=Array.from(new Set((analytics.categories||[]).map((row:any)=>row.category))) as string[];
  const categoryAccuracy=(category:string,mode:string)=>analytics.categories?.find(
    (row:any)=>row.category===category&&row.configuration===mode
  )?.accuracy;
  const metricText=(metric:any)=>metric?.denominator
    ?`${metric.numerator}/${metric.denominator} · ${(metric.rate*100).toFixed(1)}%`
    :"Unavailable (n=0)";
  const comparisons=[
    ["baseline_vs_context_grounded","Standalone → Context-grounded"],
    ["baseline_vs_spatial_grounded","Standalone → Spatial-grounded"],
    ["context_grounded_vs_spatial_grounded","Context-grounded → Spatial-grounded"],
  ] as const;
  const signed=(value:number)=>`${value>=0?"+":""}${value.toFixed(1)}`;
  const finalized=analytics.status==="completed";
  const statusLabel=finalized?"completed · final":analytics.status==="running"?"running · provisional":analytics.status;
  return <section className="snapshot panel heldout-snapshot">
    <div className="panel-title"><div><span className="eyebrow">FROZEN EVALUATION · HELD-OUT</span><h3>Evaluation results</h3></div><span>{statusLabel} · {analytics.completed??0}/{analytics.total??465} observations</span></div>
    {!rows.length?<Empty text={analytics.status==="not_started"?"No held-out results are available yet.":"The held-out run is checkpointed; scored results will appear as observations complete."}/>:<div className="result-grid heldout-grid">
      {rows.map((row:any)=>{
        const mode=row.configuration,interval=row.accuracy?.["95_ci_wilson"],latencyRow=latency[mode],tokenTotal=tokens[mode]?.total_tokens?.sum,modeMetrics=metrics[mode]||{};
        return <article className="result-card" key={`${analytics.job_id}-${mode}`}>
          <span className="result-index">{labels[mode]||mode}</span>
          <strong className="result-rate">{row.accuracy?.rate==null?"—":`${(row.accuracy.rate*100).toFixed(1)}%`}</strong>
          <p>{row.accuracy?.numerator??0}/{row.accuracy?.denominator??0} confirmed correct / attempted · {row.unresolved??0} unresolved</p>
          {interval&&<small>95% Wilson · {(interval[0]*100).toFixed(1)}–{(interval[1]*100).toFixed(1)}%</small>}
          <div className="result-meta"><span>Scorable accuracy</span><b>{metricText(modeMetrics.answer_correct)}</b></div>
          <div className="result-meta"><span>Geographical factual errors</span><b>{metricText(modeMetrics.geographical_factual_error)}</b></div>
          <div className="result-meta"><span>Mean · median · P95</span><b>{latencyRow?`${latencyRow.mean_s.toFixed(2)} · ${latencyRow.median_s.toFixed(2)} · ${latencyRow.p95_s.toFixed(2)} s`:"—"}</b></div>
          <div className="result-meta"><span>Model tokens</span><b>{tokenTotal==null?"—":tokenTotal.toLocaleString()}</b></div>
        </article>;
      })}
    </div>}
    {rows.length>0&&<>
      <div className="heldout-detail">
        <h4>Category accuracy · confirmed correct / attempted</h4>
        <div className="heldout-table-wrap"><table className="heldout-table">
          <thead><tr><th scope="col">Category</th>{modes.map(mode=><th scope="col" key={mode}>{labels[mode]}</th>)}</tr></thead>
          <tbody>{categories.map(category=><tr key={category}>
            <th scope="row">{category.split("_").map(word=>word.charAt(0).toUpperCase()+word.slice(1)).join(" ")}</th>
            {modes.map(mode=>{
              const score=categoryAccuracy(category,mode);
              return <td key={mode}>{score?`${score.numerator}/${score.denominator} · ${(score.rate*100).toFixed(1)}%`:"—"}</td>;
            })}
          </tr>)}</tbody>
        </table></div>
      </div>
      <div className="heldout-detail">
        <h4>Paired accuracy improvement</h4>
        {comparisons.map(([key,label])=>{
          const result=analytics.comparisons?.[key],stats=result?.accuracy_difference,interval=stats?.interval;
          if(!stats||stats.difference==null||!interval)return null;
          const improvement=-stats.difference*100;
          const low=-interval[1]*100,high=-interval[0]*100;
          const p=result.mcnemar_exact?.p_value_two_sided_exact;
          return <p className="heldout-comparison" key={key}>
            <b>{label}:</b> {signed(improvement)} pp (paired bootstrap 95% CI {signed(low)} to {signed(high)} pp); exact McNemar p={typeof p==="number"?p.toExponential(2):"—"}; n={stats.n}.
          </p>;
        })}
      </div>
    </>}
    <div className="snapshot-footnote">{finalized?"Final held-out metrics; references are used only for scoring after inference. This split was not used for prompt or threshold tuning.":"Partial metrics are provisional until all observations complete. Held-out references are used only for scoring after inference, never for prompt or threshold tuning."} Unsupported claims were not human-annotated, so their rate is unavailable; factual errors are a narrow scoring category, not a comprehensive hallucination rate.</div>
  </section>;
}

function Metric({ label, value, detail }: any) { return <div className="metric"><small>{label}</small><strong>{value}</strong><span>{detail}</span></div>; }
function Config({name,text}:{name:string,text:string}) { return <div className="config"><b>{name}</b><p>{text}</p></div>; }
function Empty({text}:{text:string}) { return <div className="empty">{text}</div>; }

function Playground({demo, recordedCases}: {demo:boolean; recordedCases:any[]}) {
  const [question, setQuestion] = useState("What are the WGS84 coordinates of Ciudad Guzman (Mexico)?");
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const selectedCase = recordedCases.find(item => item.question_id === selectedId) || recordedCases[0];
  const displayedResults = demo ? selectedCase?.responses || [] : results;
  const compare = async () => {
    setLoading(true); setResults([]);
    try { const r = await fetch(`${API}/api/playground/compare`, {method:"POST", headers:{ "Content-Type":"application/json"}, body:JSON.stringify({question})}); const d = await r.json(); if(!r.ok) throw new Error(d.detail || `HTTP ${r.status}`); setResults(d.results || []); }
    catch (e) { setResults([{configuration:"error", status:"connectivity", answer:String(e)}]); }
    setLoading(false);
  };
  return <div className="page"><div className="prompt"><textarea value={demo ? selectedCase?.question || "" : question} onChange={e=>setQuestion(e.target.value)} readOnly={demo} />
      {demo
        ? <select aria-label="Recorded question" value={selectedCase?.question_id || ""} onChange={e=>setSelectedId(e.target.value)}>{recordedCases.map(item=><option key={item.question_id} value={item.question_id}>{item.question_id}</option>)}</select>
        : <button onClick={compare} disabled={loading}>{loading ? "Running…" : "Compare configurations"}</button>}
    </div>
    <div className="examples">{demo ? `Recorded comparison · ${selectedCase?.question_id || "loading"} · Run ${selectedCase?.run_id || "—"}` : <>Examples: <button onClick={()=>setQuestion("What is the shortest WGS84 distance in kilometres between Paris (France) and London (United Kingdom)?")}>Distance</button><button onClick={()=>setQuestion("Does 19.4326, -99.1332 fall inside the mapped boundary of Mexico?")}>Containment</button><button onClick={()=>setQuestion("A place is listed only as Springfield. What location can you identify?")}>Ambiguity</button></>}</div>
    <div className="response-grid">{displayedResults.map((r:any,i:number)=><article className="response" key={i}><div className="response-head"><b>{r.configuration}</b><span>{r.status}</span></div><small>{demo ? "RECORDED MODEL RESPONSE · NOT LIVE" : "MODEL-GENERATED RESPONSE"}</small><strong>{r.answer || "No answer"}</strong><p>{r.explanation || r.error?.message || ""}</p>{r.verified_result!=null&&<div className="verified"><small>DETERMINISTIC TOOL RESULT</small><code>{JSON.stringify(r.verified_result)}</code></div>}{r.retrieved_context?.length>0&&<div className="verified"><small>RETRIEVED REFERENCE RECORDS ({r.retrieved_context.length})</small><code>{r.retrieved_context.map((x:any)=>x.city_name||x.country).filter(Boolean).join(", ")}</code></div>}{r.tool_trace?.length>0&&<details className="tool-details"><summary>Tool execution trace · {r.tool_trace[0].status}</summary><pre>{JSON.stringify(r.tool_trace,null,2)}</pre></details>}{!demo&&<div className="trace"><small>LATENCY</small>{Number(r.latency_s || 0).toFixed(2)} s <small>DETERMINISTIC VERIFICATION</small>{r.verification_status || "not performed"}<small>INDEPENDENT BENCHMARK SCORING</small>Not applicable to an open question</div>}</article>)}</div>
  </div>;
}

function DataExplorer({dark,demo}:{dark:boolean;demo:boolean}) {
  const [query,setQuery]=useState(""); const [items,setItems]=useState<any[]>([]);
  const [geojson,setGeojson]=useState<any>({type:"FeatureCollection",features:[]});
  const [allGeojson,setAllGeojson]=useState<any>({type:"FeatureCollection",features:[]});
  const [totalCities,setTotalCities]=useState(0); const [country,setCountry]=useState("");
  const [countryNames,setCountryNames]=useState<string[]>([]);
  const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  useEffect(()=>{if(demo){fetchJson("/demo/places.geojson").then(data=>{setAllGeojson(data);setTotalCities(data.features.length);const names=new Set<string>(data.features.map((feature:any)=>feature.properties.country));setCountryNames(Array.from(names).sort());}).catch(e=>setError(String(e))).finally(()=>setLoading(false));return;}fetch(`${API}/api/geo/country-names`).then(async r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();}).then(d=>setCountryNames(d.items||[])).catch(e=>setError(String(e)));},[demo]);
  useEffect(()=>{if(demo)return;let cancelled=false;fetch(`${API}/api/geo/cities?limit=1000${country?`&country=${encodeURIComponent(country)}`:""}`).then(async r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();}).then(d=>{if(!cancelled){setGeojson(d.geojson);setTotalCities(d.total);}}).catch(e=>{if(!cancelled)setError(String(e));}).finally(()=>{if(!cancelled)setLoading(false);});return()=>{cancelled=true;};},[country,demo]);
  const visibleGeojson=useMemo(()=>demo?{...allGeojson,features:allGeojson.features.filter((feature:any)=>!country||feature.properties.country===country)}:geojson,[allGeojson,country,demo,geojson]);
  const search=async()=>{setError("");if(demo){const term=query.trim().toLocaleLowerCase();setItems(allGeojson.features.filter((feature:any)=>[feature.properties.city_name,feature.properties.country,feature.properties.admin1_name].some((value:string)=>value?.toLocaleLowerCase().includes(term))).slice(0,30).map((feature:any)=>feature.properties));return;}try{const r=await fetch(`${API}/api/geo/search?q=${encodeURIComponent(query)}&limit=30`);if(!r.ok)throw new Error(`HTTP ${r.status}`);const d=await r.json();setItems(d.items||[]);}catch(e){setError(String(e));}};
  return <div className="page"><div className="searchbar"><Search size={18}/><input value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>e.key==="Enter"&&search()} placeholder="Search populated places"/><button onClick={search}>Search</button><select aria-label="Filter by country" value={country} onChange={e=>{setError("");if(!demo)setLoading(true);setCountry(e.target.value);}}><option value="">All countries</option>{countryNames.map(name=><option key={name}>{name}</option>)}</select></div>{error&&<div className="api-error" role="alert">{error}</div>}<div className="grid2"><section className="panel mapbox"><MapFallback data={visibleGeojson} dark={dark} demo={demo}/><div className="map-caption">{loading?"Loading mapped locations…":`Natural Earth country boundaries · ${visibleGeojson.features?.length||0} city markers of ${totalCities.toLocaleString()} places`}</div></section><section className="panel"><div className="panel-title"><h3>Locations</h3><span>{items.length} results</span></div>{!items.length&&!loading?<Empty text="Search for a place to inspect its reference record."/>:<div className="table">{items.map((r,i)=><div className="row" key={i}><b>{r.city_name}</b><span>{r.country}</span><code>{r.latitude?.toFixed(4)}, {r.longitude?.toFixed(4)}</code></div>)}</div>}</section></div></div>;
}

function MapFallback({data,dark,demo}:{data:any;dark:boolean;demo:boolean}){
  const ref=useRef<HTMLDivElement>(null);
  const latestData=useRef(data);
  const latestDark=useRef(dark);
  const mapRef=useRef<maplibregl.Map|null>(null);
  const [mapError,setMapError]=useState("");
  const [boundaryStatus,setBoundaryStatus]=useState("loading");
  useEffect(()=>{latestData.current=data;},[data]);
  useEffect(()=>{latestDark.current=dark;},[dark]);
  useEffect(()=>{
    if(!ref.current)return;
    const map=new maplibregl.Map({container:ref.current,style:{version:8,sources:{},layers:[{id:"background",type:"background",paint:{"background-color":latestDark.current?"#353a32":"#e8ebe4"}}]},center:[0,20],zoom:1});
    mapRef.current=map;
    map.addControl(new maplibregl.NavigationControl({showCompass:false}),"top-right");
    map.on("error",event=>{setMapError(event.error.message);setBoundaryStatus("error");});
    map.on("sourcedata",event=>{if(event.sourceId==="countries"&&event.isSourceLoaded)setBoundaryStatus("ready");});
    map.on("load",()=>{
      const palette=mapPalette(latestDark.current);
      map.addSource("countries",{type:"geojson",data:demo?"/demo/countries.geojson":`${API}/api/geo/country-boundaries`});
      map.addLayer({id:"country-fill",type:"fill",source:"countries",paint:{"fill-color":palette.countryFill,"fill-opacity":0.8}});
      map.addLayer({id:"country-boundaries",type:"line",source:"countries",paint:{"line-color":palette.boundary,"line-width":0.7,"line-opacity":0.9}});
      map.addSource("cities",{type:"geojson",data:latestData.current as any,cluster:true,clusterRadius:40});
      map.addLayer({id:"city-clusters",type:"circle",source:"cities",filter:["has","point_count"],paint:{"circle-color":palette.cluster,"circle-radius":["step",["get","point_count"],12,100,18,500,24],"circle-opacity":0.9,"circle-stroke-color":palette.background,"circle-stroke-width":1}});
      map.addLayer({id:"city-points",type:"circle",source:"cities",filter:["!",["has","point_count"]],paint:{"circle-color":palette.city,"circle-radius":3,"circle-stroke-width":1,"circle-stroke-color":palette.background}});
      map.on("click","city-clusters",(event)=>{
        const feature=map.queryRenderedFeatures(event.point,{layers:["city-clusters"]})[0];
        if(!feature)return;
        const source=map.getSource("cities") as maplibregl.GeoJSONSource;
        source.getClusterExpansionZoom(feature.properties?.cluster_id).then(zoom=>{
          map.easeTo({center:(feature.geometry as any).coordinates,zoom});
        }).catch(()=>{});
      });
    });
    return()=>{mapRef.current=null;map.remove();};
  },[demo]);
  useEffect(()=>{
    const map=mapRef.current;
    if(!map)return;
    const update=()=>{
      if(!map.getLayer("city-points"))return;
      const palette=mapPalette(dark);
      map.setPaintProperty("background","background-color",palette.background);
      map.setPaintProperty("country-fill","fill-color",palette.countryFill);
      map.setPaintProperty("country-boundaries","line-color",palette.boundary);
      map.setPaintProperty("city-clusters","circle-color",palette.cluster);
      map.setPaintProperty("city-clusters","circle-stroke-color",palette.background);
      map.setPaintProperty("city-points","circle-color",palette.city);
      map.setPaintProperty("city-points","circle-stroke-color",palette.background);
    };
    if(map.getLayer("city-points"))update();else map.once("load",update);
  },[dark]);
  useEffect(()=>{
    latestData.current=data;
    const map=mapRef.current;
    if(!map)return;
    const update=()=>{const source=map.getSource("cities") as maplibregl.GeoJSONSource|undefined;source?.setData(data as any);};
    if(map.getSource("cities"))update();else map.once("load",update);
  },[data]);
  return <div className="map-container"><div ref={ref} className="map"/>{boundaryStatus==="loading"&&<div className="map-status" aria-live="polite">Loading Natural Earth boundaries…</div>}{mapError&&<div className="map-error" role="alert">Map layer error: {mapError}</div>}</div>;
}

function mapPalette(dark:boolean){
  return dark
    ?{background:"#353a32",countryFill:"#444c3f",boundary:"#8d9c7d",cluster:"#a8c58b",city:"#d2efa9"}
    :{background:"#e8ebe4",countryFill:"#dbe4d0",boundary:"#91a27e",cluster:"#758d61",city:"#536b43"};
}

function BenchmarkExplorer({demo}:{demo:boolean}){
  const [rows,setRows]=useState<any[]>([]);
  const [split,setSplit]=useState("development");
  const [category,setCategory]=useState("");
  const [difficulty,setDifficulty]=useState("");
  const [search,setSearch]=useState("");
  const [page,setPage]=useState(0);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  useEffect(()=>{
    let active=true;
    (demo ? fetchJson("/demo/benchmark.json") : fetch(`${API}/api/benchmark?limit=200&split=${split}&include_reference=${split==="development"}`).then(async r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();}))
      .then(d=>{if(active)setRows((d.items||d).filter((row:any)=>split==="all"||row.split===split));})
      .catch(e=>{if(active)setError(String(e));})
      .finally(()=>{if(active)setLoading(false);});
    return()=>{active=false;};
  },[split,demo]);
  const cats=["",...Array.from(new Set(rows.map(r=>r.category)))];
  const diffs=["",...Array.from(new Set(rows.map(r=>r.difficulty)))];
  const filtered=rows.filter(r=>(!category||r.category===category)&&(!difficulty||r.difficulty===difficulty)&&(!search||r.question.toLowerCase().includes(search.toLowerCase())));
  const pageRows=filtered.slice(page*20,(page+1)*20);
  return <div className="page">{error&&<div className="api-error">{error}</div>}{loading?<Empty text="Loading benchmark questions…"/>:<><div className="filters"><select value={split} onChange={e=>{setSplit(e.target.value);setPage(0);setError("");setLoading(true);}}><option value="development">Development (references visible)</option><option value="evaluation">Held-out questions (no references)</option><option value="all">All questions (no references)</option></select><select value={category} onChange={e=>{setCategory(e.target.value);setPage(0);}}>{cats.map(c=><option key={c} value={c}>{c||"All categories"}</option>)}</select><select value={difficulty} onChange={e=>{setDifficulty(e.target.value);setPage(0);}}>{diffs.map(d=><option key={d} value={d}>{d||"All difficulties"}</option>)}</select><input placeholder="Search questions" value={search} onChange={e=>{setSearch(e.target.value);setPage(0);}}/><span>{filtered.length} questions</span></div><div className="benchmark-table">{pageRows.map(r=><article key={r.question_id}><small>{r.question_id} · {r.category} · {r.difficulty} · {r.split}</small><p>{r.question}</p>{split==="development"&&r.reference!==undefined&&<code>Development reference: {typeof r.reference==="object"?JSON.stringify(r.reference):r.reference}</code>}</article>)}</div><div className="pagination"><button disabled={page===0} onClick={()=>setPage(v=>v-1)}>Previous</button><span>Page {page+1} of {Math.max(1,Math.ceil(filtered.length/20))}</span><button disabled={(page+1)*20>=filtered.length} onClick={()=>setPage(v=>v+1)}>Next</button></div></>}</div>;
}

function ExperimentLab({demo,recordedJobs}:{demo:boolean;recordedJobs:any[]}){
  const [jobs,setJobs]=useState<any[]>([]);
  const [split,setSplit]=useState("development");
  const [mode,setMode]=useState("all");
  const [error,setError]=useState("");
  const refresh=()=>fetch(`${API}/api/experiments`).then(async r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();}).then(d=>setJobs(d.items||[])).catch(e=>setError(String(e)));
  useEffect(()=>{if(demo)return;void refresh();const timer=setInterval(()=>void refresh(),2000);return()=>clearInterval(timer);},[demo]);
  const start=async()=>{setError("");try{const r=await fetch(`${API}/api/experiments/run`,{method:"POST",headers:{ "Content-Type":"application/json"},body:JSON.stringify({split,configurations:mode==="all"?["baseline","context_grounded","spatial_grounded"]:[mode],limit:1})});const d=await r.json();if(!r.ok)throw new Error(d.detail||`HTTP ${r.status}`);void refresh();}catch(e){setError(String(e));}};
  if(demo)return <div className="page"><p className="muted">Read-only snapshot of preserved research runs. Starting experiments is disabled in this hosted demo.</p>{!recordedJobs.length?<Empty text="No exported research runs are available."/>:<div className="job-list">{recordedJobs.map(j=><article className="job" key={j.id}><div><b>{j.id.slice(0,12)}</b><span>{j.run_kind==="stratified_development_pilot"?"Development pilot":"Tool-only control"} · {j.status}</span></div><progress value={j.progress} max={1}/><code>{j.completed} / {j.total} · {j.actual_model || "recorded model"}</code></article>)}</div>}</div>;
  return <div className="page">{error&&<div className="api-error" role="alert">{error}</div>}<section className="panel experiment-controls"><select value={split} onChange={e=>setSplit(e.target.value)}><option>development</option><option>evaluation</option></select><select value={mode} onChange={e=>setMode(e.target.value)}><option value="all">All primary configurations</option><option value="baseline">Standalone</option><option value="context_grounded">Context-grounded</option><option value="spatial_grounded">Spatial-grounded</option></select><button onClick={start}>Start 1-question smoke job</button></section>{!jobs.length?<Empty text="No experiment jobs recorded."/>:<div className="job-list">{jobs.map(j=><article className="job" key={j.id}><div><b>{j.id.slice(0,12)}</b><span>{j.status}</span></div><progress value={j.progress} max={1}/><code>{j.completed} / {j.total}</code></article>)}</div>}</div>;
}

function ErrorAnalysis({analytics}:any){const errors=analytics?.errors||[];const manual=(analytics?.summary||[]).reduce((sum:number,row:any)=>sum+(row.manual_review||0),0);return <div className="page"><section className="panel"><div className="panel-title"><h3>Automatically scored incorrect observations</h3><span>{errors.length} observations</span></div><p className="muted">Manual-review cases: {manual}. Incorrect answers are not automatically labeled hallucinations.</p>{!errors.length?<Empty text="No automatically scored errors in the selected experiment data."/>:<div className="table">{errors.slice(0,100).map((e:any,i:number)=><div className="row" key={i}><b>{e.question_id}</b><span>{e.category}</span><code>{e.outcome}</code></div>)}</div>}</section></div>}

function Findings({analytics,heldoutAnalytics}:any){
  const rows=analytics?.summary||[];
  return <div className="page">
    <div className="findings">
      <article><span className="eyebrow">RESEARCH STATUS</span><h2>{rows.length?`Development run: ${analytics.status} · ${analytics.completed}/${analytics.total} observations`:"No scored development findings available."}</h2><p>Single-model results are preliminary and do not establish general performance or scientific novelty.</p>{rows.map((r:any)=><p key={r.configuration}>{r.configuration}: {r.accuracy?.numerator??0}/{r.accuracy?.denominator??0} scored correct; manual review {r.manual_review??0}.</p>)}</article>
      <article><h3>Methodology</h3><p>Natural Earth 1:10m reference layers, WGS84 ellipsoidal calculations, deterministic argument validation, and continuous numerical error preservation.</p></article>
      <article><h3>Known limitations</h3><p>Natural Earth uses generalized and de facto boundaries. Population estimates vary, inland coverage is biased, coastal and island coverage is limited, and difficulty labels are not calibrated against model performance.</p></article>
    </div>
    <HeldoutSnapshot analytics={heldoutAnalytics}/>
  </div>;
}
