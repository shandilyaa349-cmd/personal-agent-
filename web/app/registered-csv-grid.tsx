"use client";
import {useState} from "react";
const MAX_ROWS=60,MAX_COLS=20,MAX_TEXT=2000;
type Csv={rows:string[][];eol:string;trailing:boolean};
export function parseRegisteredCsv(text:string):Csv|null{
 const rows:string[][]=[];let row:string[]=[],cell="",quoted=false,closed=false;const trailing=/[\r\n]$/.test(text),eol=text.includes("\r\n")?"\r\n":"\n";
 const push=()=>{row.push(cell);cell="";closed=false};
 const finish=()=>{push();rows.push(row);row=[]};
 for(let i=0;i<text.length;i++){
  const c=text[i];
  if(quoted){if(c==='"'){if(text[i+1]==='"'){cell+='"';i++}else{quoted=false;closed=true}}else cell+=c;continue}
  if(c==='"'&&!cell&&!closed){quoted=true;continue}
  if(c===','){push();continue}
  if(c==='\n'||c==='\r'){if(c==='\r'&&text[i+1]==='\n')i++;finish();continue}
  if(closed||c==='"')return null;
  cell+=c;
 }
 if(quoted)return null;
 if(!trailing||row.length||cell||closed)finish();
 if(!rows.length||rows.length>MAX_ROWS||rows.some(r=>r.length>MAX_COLS))return null;
 return {rows,eol,trailing};
}
export const serializeRegisteredCsv=(csv:Csv)=>csv.rows.map(row=>row.map(val=>/[,"\r\n]/.test(val)?'"'+val.replaceAll('"','""')+'"':val).join(",")).join(csv.eol)+(csv.trailing?csv.eol:"");
export function RegisteredCsvGrid({value,onChange,disabled}:{value:string;onChange:(text:string)=>void;disabled:boolean}){
 const [error,setError]=useState("");const parsed=parseRegisteredCsv(value);
 if(!parsed)return <p className="notice">Grid unavailable for this CSV (invalid quoting or over {MAX_ROWS} rows / {MAX_COLS} columns). Use the exact text editor; no rows were discarded.</p>;
 const width=Math.max(...parsed.rows.map(row=>row.length),1);
 const modify=(rows:string[][])=>{const next=serializeRegisteredCsv({...parsed,rows});if(next.length>MAX_TEXT){setError("Edit would exceed the 2,000-character registered file limit. No changes applied.");return}setError("");onChange(next)};
 const change=(r:number,c:number,cell:string)=>{const next=parsed.rows.map(row=>row.slice());while(next[r].length<=c)next[r].push("");next[r][c]=cell;modify(next)};
 return <div className="registered-csv-grid"><p className="fine">CSV grid · {parsed.rows.length} rows / {width} columns. Text values only; formulas are not evaluated. Saving creates a new approved immutable revision. Spreadsheet programs may interpret formula-looking values.</p>
 {error&&<p role="alert" className="notice error">{error}</p>}
 <div style={{overflowX:"auto"}}><table aria-label="Editable registered CSV"><thead><tr><th scope="col">Row</th>{Array.from({length:width},(_,c)=><th scope="col" key={c}>{String.fromCharCode(65+c)}</th>)}</tr></thead><tbody>{parsed.rows.map((row,r)=><tr key={r}><th scope="row">{r+1}</th>{Array.from({length:width},(_,c)=><td key={c}><textarea rows={1} aria-label={"Cell "+String.fromCharCode(65+c)+(r+1)} value={row[c]??""} disabled={disabled} spellCheck={false} onChange={e=>change(r,c,e.target.value)}/></td>)}</tr>)}</tbody></table></div>
 <div className="settings-actions"><button className="btn secondary small" type="button" disabled={disabled||parsed.rows.length>=MAX_ROWS} onClick={()=>modify([...parsed.rows,Array(width).fill("")])}>Add CSV row</button><button className="btn secondary small" type="button" disabled={disabled||width>=MAX_COLS} onClick={()=>modify(parsed.rows.map(row=>[...row,...Array(width-row.length+1).fill("")]))}>Add CSV column</button></div>
 </div>
}
export function RevisionDiff({diff}:{diff:string}){
 return <pre className="result revision-diff" aria-label="Exact revision diff">{diff.split("\n").map((line,i)=><span key={i} className={line.startsWith("@@")?"diff-range":line.startsWith("+")&&!line.startsWith("+++")?"diff-add":line.startsWith("-")&&!line.startsWith("---")?"diff-remove":undefined}>{line}{"\n"}</span>)}</pre>
}
