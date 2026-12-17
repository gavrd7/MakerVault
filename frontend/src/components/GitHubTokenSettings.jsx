import React, {useEffect, useState} from "react";
import {apiFetch} from "../api";

const endpoint = "/api/printing/slicer/engines/operations/";

export function GitHubTokenSettings({state: suppliedState, onChanged}) {
  const [localState,setLocalState] = useState(null);
  const [token,setToken] = useState("");
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState("");
  const [error,setError] = useState("");
  const state = suppliedState || localState;
  useEffect(()=>{
    if (suppliedState) return;
    let active = true;
    apiFetch(endpoint + "?view=status").then(result=>{if(active)setLocalState(result);})
      .catch(err=>{if(active)setError(err.message);});
    return ()=>{active=false;};
  },[suppliedState]);
  const save = async(value)=>{
    setBusy(true);setNotice("");setError("");
    try {
      const result = await apiFetch(endpoint,{method:"POST",body:{github_token:value}});
      setToken("");
      setLocalState(previous=>({...previous,github_token_configured:result.github_token_configured}));
      setNotice(value ? "Token saved securely. Release discovery will retry automatically." : "Token removed. Anonymous discovery is active.");
      await onChanged?.();
    } catch(err){setError(err.message);}
    finally{setBusy(false);}
  };
  if (state && !state.can_manage_github_token) return null;
  return <article className="settingsIntegrationCard" style={{display:"flex",flexDirection:"column",gap:"0.9rem",padding:"1rem",border:"1px solid currentColor",borderRadius:"0.75rem",minWidth:0}}>
    <div style={{display:"grid",gap:"0.4rem"}}>
      <strong>Optional GitHub API access</strong>
      <small>Increase the API allowance for official slicer releases and profiles. A token is not required for normal operation.</small>
      <small>Create a <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer">fine-grained personal access token</a> with an expiry date and public read-only access. No private repository or write permissions are needed.</small>
    </div>
    {error && <p role="alert" className="integrationError">{error}</p>}
    {!state ? <small>Checking credential settings…</small> :
      state.github_token_environment ? <small>Managed by MAKERVAULT_GITHUB_TOKEN in the server environment.</small> :
      <form onSubmit={event=>{event.preventDefault();if(token.trim())save(token.trim());}} style={{display:"grid",gap:"0.75rem",minWidth:0}}>
        <small>{state.github_token_configured ? "Encrypted token configured." : "No token configured. Anonymous discovery is active."}</small>
        <label style={{display:"grid",gap:"0.4rem",minWidth:0}}>GitHub personal access token
          <input type="password" autoComplete="new-password" value={token} onChange={event=>setToken(event.target.value)} maxLength={255} placeholder={state.github_token_configured?"Enter a replacement token":"Enter a token"} style={{width:"100%",boxSizing:"border-box",minWidth:0}}/>
        </label>
        <div style={{display:"flex",flexWrap:"wrap",gap:"0.5rem"}}>
          <button type="submit" disabled={busy || !token.trim() || !state.host_updater_connected}>Save token</button>
          {state.github_token_configured && <button type="button" className="secondary" disabled={busy || !state.host_updater_connected} onClick={()=>save("")}>Remove token</button>}
        </div>
        {!state.host_updater_connected && <small>Connect the installer before changing this setting.</small>}
      </form>}
    {notice && <p role="status">{notice}</p>}
  </article>;
}
