import { useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { words } from "../lib/names";
import { Alert, Empty, Field, Load, NeedSelection, Panel, Screen, cap, pct } from "../components/ui";
import { ReportSheets } from "../components/ReportSheets";
import { statusBadge } from "./projects";
import { ScenarioReplay } from "./robustness";
import { SettingsPage } from "./account";

const FORMATS: ["pdf" | "markdown" | "json" | "csv", string, string][] = [
  ["pdf", "PDF", "The sheets above, to print, send and file"], ["markdown", "Markdown", "The same as text, for a repository or a wiki"],
  ["csv", "CSV", "Every assembly as a row, with its dimensions and results"], ["json", "JSON", "Everything, for another program"]];

export function ReportsScreen() {
  const { projectId, experimentId, scenarioId, setExperiment, setModel, go } = useApp();
  const list = useAsync(projectId ? () => api.experiments(projectId) : null, [projectId]);
  const report = useAsync(experimentId ? () => api.report(experimentId) : null, [experimentId]);
  const health = useAsync(() => api.health(), []);
  const exp = useExperiment();
  const [typed, setTyped] = useState<string | null>(null);
  const [replay, setReplay] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Awaited<ReturnType<typeof api.explain>> | null>(null);
  const [asking, setAsking] = useState(false);
  if (!projectId) return <NeedSelection what="project" />;
  const scenario = typed ?? scenarioId ?? "S000001";
  const ask = async () => {
    if (!experimentId) return;
    setAsking(true);
    try { setAnswer(await api.explain(experimentId, question)); } catch (e) { setAnswer({ available: false, reason: (e as Error).message }); } finally { setAsking(false); health.reload(); }
  };
  const ai = health.data?.ai;
  return (
    <Screen title={experimentId ? `Report on ${exp.data ? `“${exp.data.name}”` : "…"}` : "Reports"} about={experimentId ? "Put together from the stored run, with the assumptions and limits that belong to it." : "Choose an experiment."}
      leftLabel="Experiments" leftWidth={284} leftFlush left={<Load state={list}>{(rows) => rows.length === 0 ? <Empty title="No experiment yet" action={<button className="btn" onClick={() => go("builder")}>Build one</button>} /> : (
        <div className="list" style={{ paddingTop: 10 }}>{rows.map((e) => <button key={e.id} className={`list-item ${e.id === experimentId ? "selected" : ""}`} aria-current={e.id === experimentId} onClick={() => { setExperiment(e.id); setModel(e.model_id); setReplay(null); setAnswer(null); }}>
          <span className="name">{e.name}<small>{e.summary ? `${e.summary.scenarios.completed.toLocaleString("en-GB")} assemblies, ${pct(e.summary.all_constraints.pass_fraction, 0)} pass` : words(e.status)}</small></span>{e.status !== "completed" && statusBadge(e.status)}</button>)}</div>)}</Load>}>
      {experimentId && (exp.data?.summary?.scenarios.valid ?? 0) > 0 && <ReportSheets experimentId={experimentId} />}
      {experimentId && <Load state={report} label="Assembling the report">{(r) => (<>
        <div className="exports">{FORMATS.map(([f, name, about]) => <a key={f} href={api.reportUrl(experimentId, f)} target="_blank" rel="noreferrer" download={f === "csv" || f === "pdf" ? "" : undefined}><b>{name}</b><span>{about}</span></a>)}</div>
        <div className="grid2">
          <Panel title="What it assumes"><ul className="notes">{r.assumptions.length ? r.assumptions.map((a, i) => <li key={i}>{cap(a.replace(/\^3/g, "³"))}</li>) : <li>Nothing is recorded for this model.</li>}</ul></Panel>
          <Panel title="What it cannot say"><ul className="notes">{r.synthetic_notice && <li>{r.synthetic_notice}</li>}{r.limitations.map((a, i) => <li key={i}>{cap(a)}</li>)}</ul></Panel></div>
      </>)}</Load>}
      {experimentId && <Panel title="Simulate one assembly again">
        <p className="muted" style={{ marginBottom: 10 }}>From the stored dimensions; every result is compared with the stored one.</p>
        <div className="row center" style={{ gap: 8 }}><input className="input mono" style={{ width: 120 }} value={scenario} aria-label="Scenario id" onChange={(e) => setTyped(e.target.value.trim())} onKeyDown={(e) => { if (e.key === "Enter" && /^S\d{6}$/.test(scenario)) setReplay(scenario); }} />
          <button className="btn" disabled={!/^S\d{6}$/.test(scenario)} onClick={() => setReplay(scenario)}>Replay</button></div></Panel>}
      {experimentId && replay && <ScenarioReplay experimentId={experimentId} scenario={replay} constraints={exp.data?.manifest.config.constraints ?? []} onClose={() => setReplay(null)} />}
      {experimentId && ai && <Panel title="Ask about the results">
        {!ai.available ? <p className="note" style={{ marginTop: 0 }}>Optional, and not set up here: {ai.reason}. It needs a local Ollama server with a model, or MOTIONPROOF_AI_PROVIDER, MOTIONPROOF_AI_KEY and MOTIONPROOF_AI_MODEL on the server. Nothing else in MotionProof depends on it.</p> : (
          <div className="col" style={{ gap: 12, maxWidth: 720 }}>
            {ai.cloud ? <Alert kind="warn">Your question and a summary of the results (no CAD files) are sent to {ai.host}. {ai.used_today ?? 0} of {ai.daily_limit} questions used today.</Alert> : <p className="note">Answered by {ai.model} on this computer.</p>}
            <Field label="Question"><textarea rows={3} value={question} placeholder="Which tolerances drive the positioning failures?" onChange={(e) => setQuestion(e.target.value)} /></Field>
            <div><button className="btn" disabled={asking || question.trim().length === 0} onClick={() => void ask()}>{asking ? "Writing…" : "Ask"}</button></div>
            {answer && (answer.available ? <><div style={{ whiteSpace: "pre-wrap" }}>{answer.answer}</div><p className="small faint">{answer.disclaimer}</p></> : <Alert kind="warn">{answer.reason}</Alert>)}</div>)}</Panel>}
    </Screen>
  );
}

export function SettingsScreen() {
  return <SettingsPage />;
}
