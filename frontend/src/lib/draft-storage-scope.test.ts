import { afterEach, describe, expect, it, vi } from 'vitest'
import { storageScope, type MeResponse } from '@/api/auth'
import { clearDraft, draftDatabaseName, loadDraft, loadLegacyDrafts, loadOtherTabDrafts, pruneOrphanDrafts, saveDraft } from './draft-store'

function me(id:string, instance='service-a', mode:MeResponse['auth_mode']='multi_user'):MeResponse {
  return {auth_mode:mode,storage_instance:instance,user:{id,username:id,display_name:id,role:'member',status:'active'},
    site:{auth_mode:mode,site_title:'synthetic',announcement:'',registration_enabled:true,guest_enabled:false}}
}

// Tiny deterministic IndexedDB API double; exercises actual storage operations
// and records which database each opens. Browser integration is separate.
function installIDB() {
  const databases=new Map<string,Map<string,any>>()
  const opens:string[]=[]
  function db(name:string) {
    let rows=databases.get(name)
    if(!rows){rows=new Map();databases.set(name,rows)}
    return rows
  }
  function result(value:unknown) {
    const req:any={result:value}
    queueMicrotask(()=>req.onsuccess?.())
    return req
  }
  vi.stubGlobal('indexedDB',{
    open(name:string) {
      opens.push(name)
      const rows=db(name)
      return result({
        close(){},
        transaction(){
          const tx:any={}
          const finish=()=>queueMicrotask(()=>tx.oncomplete?.())
          tx.objectStore=()=>({
            put(row:any){rows.set(row.key,row);finish()},
            delete(key:string){rows.delete(key);finish()},
            get(key:string){return result(rows.get(key))},
            getAll(){return result([...rows.values()])},
            index(){return {getAll([projectId,nodeId]:string[]){return result([...rows.values()].filter(row=>row.projectId===projectId&&row.nodeId===nodeId))}}}
          })
          return tx
        }
      })
    }
  })
  return {databases,opens,db}
}
afterEach(()=>vi.unstubAllGlobals())

describe('account and deployment draft separation',()=>{
  it('requires verified identity and separates same account across installations/base paths',()=>{
    expect(storageScope(undefined)).toBeNull()
    expect(storageScope({...me('alice'),user:null})).toBeNull()
    expect(storageScope({...me('alice'),storage_instance:null})).toBeNull()
    expect(storageScope(me('local','service-a','multi_user'))).toBeNull()
    expect(storageScope(me('alice'),'base1')).not.toBe(storageScope(me('alice'),'base2'))
    expect(storageScope(me('alice','service-a'))).not.toBe(storageScope(me('alice','service-b')))
  })

  it('A/B share project/node/tab IDs without read, deletion or prune interference',async()=>{
    const mock=installIDB()
    const a=storageScope(me('alice'))!, b=storageScope(me('bob'))!, other=storageScope(me('alice','service-b'))!
    const fields={projectId:'project',nodeId:'node',tabSessionId:'tab'}
    await saveDraft({scope:a,...fields,content:'private A'})
    await saveDraft({scope:b,...fields,content:'private B'})
    await saveDraft({scope:a,...fields,tabSessionId:'another-tab',content:'A other tab'})
    expect((await loadDraft(a,'project','node','tab'))?.content).toBe('private A')
    expect((await loadDraft(b,'project','node','tab'))?.content).toBe('private B')
    expect(await loadDraft(other,'project','node','tab')).toBeNull()
    expect((await loadOtherTabDrafts(a,'project','node','tab')).map(r=>r.content)).toEqual(['A other tab'])
    expect(await loadOtherTabDrafts(b,'project','node','tab')).toEqual([])
    await clearDraft(b,'project','node','tab')
    expect(await loadDraft(b,'project','node','tab')).toBeNull()
    expect((await loadDraft(a,'project','node','tab'))?.content).toBe('private A')
    await saveDraft({scope:b,...fields,content:'new B'})
    expect(await pruneOrphanDrafts(b,['project'],{project:[]})).toBe(1)
    expect((await loadDraft(a,'project','node','tab'))?.content).toBe('private A')
    // An inaccessible/missing project is NOT evidence of deletion.
    expect(await pruneOrphanDrafts(a,['another-project'],{})).toBe(0)
    const openCount=mock.opens.length
    await clearDraft(null,'project','node','tab')
    expect((await saveDraft({scope:null,...fields,content:'unknown'})).status).toBe('unavailable')
    expect(await loadDraft(null,'project','node','tab')).toBeNull()
    expect(mock.opens.length).toBe(openCount)
    expect(draftDatabaseName(a)).not.toBe(draftDatabaseName(b))
  })

  it('keeps v1 history isolated: multi user cannot read it; local explicit recovery never mutates it',async()=>{
    const mock=installIDB()
    const old={key:'project::node::tab',projectId:'project',nodeId:'node',tabSessionId:'tab',content:'legacy',updatedAt:1,baseContentHash:null,baseChars:0}
    mock.db('storyweaver-drafts').set(old.key,old)
    const local=storageScope(me('local','service-a','local'))!, a=storageScope(me('alice'))!
    expect(await loadLegacyDrafts(a,'project','node')).toEqual([])
    expect(mock.opens).toEqual([])
    expect(await loadDraft(local,'project','node','tab')).toBeNull()
    expect(await loadLegacyDrafts(local,'project','node')).toEqual([old])
    await saveDraft({scope:local,projectId:'project',nodeId:'node',tabSessionId:'tab',content:'explicit copy'})
    expect(mock.db('storyweaver-drafts').get(old.key)).toEqual(old)
    await pruneOrphanDrafts(local,['project'],{project:[]})
    expect(mock.db('storyweaver-drafts').get(old.key)).toEqual(old)
  })
})