import test from 'node:test';
import assert from 'node:assert/strict';
import { app, fixture, identity } from './fixture.mjs';

const origin = 'https://example.test';
const choice = {person:'Tony',id:'P38',priority:'优先',actions:['调货'],note:'模拟',revision:0};
function client(env=fixture()) {
  return async (who='Tony',body,extra={}) => {
    const path = body ? '/api/choice' : '/api/state';
    const res = await app.fetch(new Request(origin+path,{
      headers:{...(who ? identity(who) : {}),Origin:origin,'Content-Type':'application/json',...extra},
      method:body ? 'PUT' : 'GET', body:body ? JSON.stringify(body) : undefined,
    }),env);
    return {status:res.status,body:await res.json()};
  };
}
test('private page and records require a known site identity',async () => {
  const env = fixture(), query = client(env);
  for (const name of ['', 'Other']) {
    assert.equal((await query(name)).status,403);
    assert.equal((await app.fetch(new Request(origin,{headers:name ? identity(name) : {}}),env)).status,403);
  }
  assert.equal((await query('Tony',undefined,{'oai-authenticated-user-id':''})).status,403);
  assert.equal((await app.fetch(new Request(origin+'/health'),env)).status,200);
  assert.equal((await query('Sara',choice)).status,403);
  assert.equal((await query('Tony',{...choice,person:'Sara'})).status,403);
  assert.equal((await query('Tony',choice,{Origin:'https://other.test'})).status,403);
  assert.deepEqual((await query('Tony')).body.records,[]);
});
test('two accounts edit the same feature independently and both can review it',async () => {
  const query = client();
  const saves = await Promise.all([query('Tony',choice),query('Sara',{...choice,person:'Sara',priority:'以后',note:'仅收货'})]);
  assert.deepEqual(saves.map(s=>s.status),[200,200]);
  for (const name of ['Tony','Sara']) {
    const all = (await query(name)).body.records;
    assert.deepEqual(all.map(r=>r.note).sort(),['模拟','仅收货'].sort());
    assert.ok(all.every(r => r.revision===1 && !r.author_id));
    const tony = all.find(r=>r.person==='Tony');
    assert.deepEqual([tony.priority,...tony.actions],['优先','调货']);
  }
  assert.equal((await query('Sara',{...choice,person:'Sara',revision:1,note:'调整范围'})).status,200);
  assert.equal((await query()).body.records.find(r=>r.person==='Tony').revision,1);
});
test('only the verified replacement can continue the previous Sara records, with revision checks',async () => {
  const env = fixture(), query = client(env);
  const original = {...choice,person:'Sara',note:'原备注'};
  const edit = {...original,revision:1,note:'补充备注'};
  const next = identity('Replacement');
  assert.equal((await query('Sara',original)).status,200);
  assert.equal((await query('Tony',choice)).status,200);
  env.SARA_EMAIL = next['oai-authenticated-user-email'];
  assert.equal((await query('Replacement')).body.person,'Sara');
  assert.equal((await query('Replacement',edit)).body.error,'identity');
  env.SARA_PREVIOUS_AUTHOR_ID = identity('Sara')['oai-authenticated-user-id'];
  assert.equal((await query('Sara')).status,403);
  assert.equal((await query('Sara',edit)).status,403);
  assert.equal((await query('Replacement',choice)).status,403);
  assert.equal((await query('Tony',edit)).status,403);
  const stale = await query('Replacement',{...edit,revision:0});
  assert.equal(stale.status,409);
  assert.equal(stale.body.current.note,original.note);
  assert.equal((await query('Replacement',edit)).body.revision,2);
  delete env.SARA_PREVIOUS_AUTHOR_ID;
  assert.equal((await query('Replacement',edit)).body.revision,2);
  assert.equal((await query('Replacement',{...edit,revision:2,priority:'以后'})).body.revision,3);
  const all = (await query('Tony')).body.records;
  assert.equal(all.length,2);
  assert.equal(all.find(r=>r.person==='Tony').revision,1);
  assert.equal(all.find(r=>r.person==='Sara').note,edit.note);
});
test('concurrent changes conflict, idempotent replay succeeds, empty overrides persist',async () => {
  const query = client();
  assert.equal((await query('Tony',choice)).body.revision,1);
  assert.equal((await query('Tony',choice)).body.revision,1);
  const stale = await query('Tony',{...choice,priority:'不做'});
  assert.equal(stale.status,409);
  assert.equal(stale.body.current.priority,'优先');
  const clear = {...choice,actions:[],note:'',priority:'',revision:1};
  assert.equal((await query('Tony',clear)).body.revision,2);
  assert.equal((await query('Tony',clear)).body.revision,2);
  assert.equal((await query('Tony',{...choice,revision:1})).status,409);
  assert.equal((await query('Tony',{...choice,revision:2},{'oai-authenticated-user-id':'other'})).status,409);
  const saved = (await query()).body.records[0];
  assert.deepEqual([saved.priority,saved.actions,saved.note],['',[],'']);
});
test('invalid feature, scope, priority, revision or note does not get written',async () => {
  const query = client();
  for (const invalid of [{id:'unknown'},{id:'toString'},{actions:['不存在']},{actions:['调货','调货']},
      {priority:'invalid'},{revision:-1},{revision:0.5},{note:'x'.repeat(241)},{note:'\n'}]) {
    assert.equal((await query('Tony',{...choice,...invalid})).status,400);
  }
  assert.equal((await query()).body.records.length,0);
});
test('catalog comes from the complete source template without local storage or secrets',async () => {
  const res = await app.fetch(new Request(origin,{headers:identity('Tony')}),fixture());
  const html = await res.text();
  const rows = JSON.parse(html.match(/id="features">([\s\S]*?)<\/script>/)[1]);
  assert.equal(rows.length,261);
  assert.equal(rows.filter(r => r.defaultPriority).length,14);
  assert.equal(new Set(rows.map(r=>r.id)).size,rows.length);
  assert.doesNotMatch(html,/localStorage|@example\.test|@p9card\.games|POSPAL_\w+|synthetic-/);
  assert.match(res.headers.get('cache-control'),/no-store/);
});
