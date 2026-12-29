/** 本地阅读位置与试稿绑定已验证账号和服务；旧无作用域键不读写、不删除。 */
export interface WritingResume { nodeId:string;mode:'read'|'edit';updatedAt:number }
function key(scope:string|null,projectId:string,kind:string,nodeId?:string,mode?:string){
  return scope?['storyweaver.resume.v2',encodeURIComponent(scope),projectId,kind,nodeId,mode].filter(x=>x!==undefined).join('.') : null
}
export function readWritingResume(scope:string|null,projectId:string,storage?:Storage):WritingResume|null{
  const k=key(scope,projectId,'position');if(!k)return null
  try{const value=JSON.parse((storage??window.localStorage).getItem(k)??'null');return value&&typeof value.nodeId==='string'&&['read','edit'].includes(value.mode)&&typeof value.updatedAt==='number'?value:null}catch{return null}
}
export function writeWritingResume(scope:string|null,projectId:string,nodeId:string,mode:WritingResume['mode'],storage?:Storage):void{
  const k=key(scope,projectId,'position');if(!k)return
  try{(storage??window.localStorage).setItem(k,JSON.stringify({nodeId,mode,updatedAt:Date.now()}))}catch{/* 隐私模式或配额不足，正常创作不中断 */}
}
function readSession<T>(k:string|null):T|null{if(!k)return null;try{return JSON.parse(window.sessionStorage.getItem(k)??'null') as T|null}catch{return null}}
function writeSession(k:string|null,value:unknown):void{if(!k)return;try{const data=JSON.stringify(value);if(data.length<=600000)window.sessionStorage.setItem(k,data)}catch{/* 暂存失败不阻断创作 */}}
function clearSession(k:string|null):void{if(!k)return;try{window.sessionStorage.removeItem(k)}catch{/* ignore */}}
export function readQuickPreview<T>(scope:string|null,projectId:string,nodeId:string,mode:string):T|null{return readSession(key(scope,projectId,'complete',nodeId,mode))}
export function writeQuickPreview(scope:string|null,projectId:string,nodeId:string,mode:string,value:unknown):void{writeSession(key(scope,projectId,'complete',nodeId,mode),value)}
export function clearQuickPreview(scope:string|null,projectId:string,nodeId:string,mode:string):void{clearSession(key(scope,projectId,'complete',nodeId,mode))}
/** 只有收到完整 done 后才是正式候选；中断片段另存，绝不伪装为可直接采用的结果。 */
export interface InterruptedPreview {text:string;baseHash:string|null;updatedAt:number}
export function readInterruptedPreview(scope:string|null,projectId:string,nodeId:string,mode:string):InterruptedPreview|null{
 const item=readSession<InterruptedPreview>(key(scope,projectId,'partial',nodeId,mode))
 return item&&typeof item.text==='string'&&item.text.trim()&&typeof item.updatedAt==='number'?item:null
}
export function writeInterruptedPreview(scope:string|null,projectId:string,nodeId:string,mode:string,item:InterruptedPreview):void{writeSession(key(scope,projectId,'partial',nodeId,mode),item)}
export function clearInterruptedPreview(scope:string|null,projectId:string,nodeId:string,mode:string):void{clearSession(key(scope,projectId,'partial',nodeId,mode))}
