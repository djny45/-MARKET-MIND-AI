"use client";
import {PanelHeader} from "@/components/ui";
import {MARKETS} from "@/lib/market";
import type {AgentStats,ConsensusView} from "@/lib/types";
export function ConsensusBoard({consensus,stats,focus}:{consensus:ConsensusView[];stats:AgentStats;focus:string}){
 const count=consensus.reduce((n,item)=>n+item.count,0);
 return <div className="panel flex flex-col overflow-hidden rounded-xl">
  <PanelHeader title="Research Consensus" subtitle={count>0?String(count)+" provider-backed research observations":"Consensus unavailable — no verified signal records"} accent="#4fe6d8"/>
  <div className="divide-y divide-line/50">{MARKETS.map(market=>{const view=consensus.find(x=>x.market===market.key);return <div key={market.key} className="flex items-center justify-between px-3 py-3"><span className="font-mono text-[9px] text-muted">{market.label}</span><span className="font-mono text-[9px] text-muted">{view&&view.count>0?view.bias.toUpperCase():"UNAVAILABLE"}</span></div>})}</div>
  <div className="border-t border-line/70 bg-black/20 px-3 py-3"><div className="flex justify-between"><span className="label">Agent records</span><span className="font-mono text-[10px] text-muted">{stats.total>0?stats.total:"unavailable"}</span></div><div className="mt-2 flex justify-between"><span className="label">Accuracy</span><span className="font-mono text-[10px] text-muted">not measured</span></div><div className="mt-1 flex justify-between"><span className="label">P&L</span><span className="font-mono text-[10px] text-muted">not published</span></div><div className="mt-2 font-mono text-[8px] text-muted uppercase">{focus} desk · research only</div></div>
 </div>;
}
