import {TerminalShell} from "@/components/TerminalShell";
import {loadSnapshot} from "@/lib/snapshot";
export const dynamic="force-dynamic";
export default async function HomePage(){const {snapshot,unavailable,reason}=await loadSnapshot();return <TerminalShell initialSnapshot={snapshot} unavailableReason={unavailable?reason:null}/>;}
