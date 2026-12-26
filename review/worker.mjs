// The build appends the default export with the retained London page and its action allowlist.
function createReview(page, controls) {
  const headers = {
    'Cache-Control': 'private, no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
  };
  const json = (data, status = 200) => Response.json(data, { status, headers });
  const fail = (status, error) => json({ error }, status);
  const fields = 'person, feature, priority, actions, note, revision, updated_at';

  function participant(req, env) {
    const id = req.headers.get('oai-authenticated-user-id');
    const email = req.headers.get('oai-authenticated-user-email')?.trim().toLowerCase();
    const tony = env.TONY_EMAIL?.trim().toLowerCase();
    const sara = env.SARA_EMAIL?.trim().toLowerCase();
    if (!id || !email || !tony || !sara || tony === sara) return null;
    const person = email === tony ? 'Tony' : email === sara ? 'Sara' : null;
    return person && { id, person };
  }

  function record(row) {
    return {
      person: row.person, id: row.feature, priority: row.priority, actions: JSON.parse(row.actions),
      note: row.note, revision: row.revision, updated: row.updated_at.replace(' ', 'T') + 'Z',
    };
  }

  async function save(req, env, current) {
    if (req.headers.get('Origin') !== new URL(req.url).origin ||
        req.headers.get('Content-Type')?.split(';')[0] !== 'application/json') return fail(403, 'origin');
    if (Number(req.headers.get('Content-Length')) > 8192) return fail(413, 'size');
    let input;
    try {
      const body = await req.text();
      if (body.length > 8192) return fail(413, 'size');
      input = JSON.parse(body);
    } catch { return fail(400, 'json'); }
    if (input?.person !== current.person) return fail(403, 'person');
    const { id, priority, actions, note, revision } = input;
    if (typeof id !== 'string' || !Object.hasOwn(controls, id) ||
        !['', '优先', '以后', '不做'].includes(priority) ||
        !Number.isSafeInteger(revision) || revision < 0 ||
        typeof note !== 'string' || note.length > 240 || /[\r\n\u0000]/.test(note) ||
        !Array.isArray(actions) || new Set(actions).size !== actions.length ||
        !actions.every(a => controls[id].includes(a))) return fail(400, 'invalid');
    const scope = JSON.stringify(controls[id].filter(a => actions.includes(a)));
    const args = [priority, scope, note, current.id, current.person, id];
    // A verified replacement can take over Sara's existing rows on the next edit.
    // The former author's ID never grants login or access to Tony's records.
    const previous = current.person === 'Sara' ? env.SARA_PREVIOUS_AUTHOR_ID || current.id : current.id;
    const owner = 'person=? AND feature=? AND author_id IN (?, ?)';
    // One statement per change. A cleared entry keeps its revision and overrides any historical preset.
    const stmt = revision === 0
      ? env.DB.prepare('INSERT INTO review_choices (priority, actions, note, author_id, person, feature, revision) ' +
          'VALUES (?, ?, ?, ?, ?, ?, 1) ON CONFLICT(person, feature) DO NOTHING RETURNING ' + fields)
          .bind(...args)
      : env.DB.prepare('UPDATE review_choices SET priority=?, actions=?, note=?, author_id=?, revision=revision+1, updated_at=CURRENT_TIMESTAMP ' +
          'WHERE ' + owner + ' AND revision=? RETURNING ' + fields)
          .bind(...args, current.id, previous, revision);
    const changed = await stmt.first();
    if (changed) return json(record(changed));
    const existing = await env.DB.prepare('SELECT ' + fields + ' FROM review_choices WHERE ' + owner)
      .bind(current.person, id, current.id, previous).first();
    if (!existing) return fail(409, 'identity');
    if (existing.note === note && existing.priority === priority && existing.actions === scope) {
      return json(record(existing));
    }
    return json({ error: 'conflict', current: record(existing) }, 409);
  }

  return {
    async fetch(req, env) {
      try {
        const path = new URL(req.url).pathname;
        if (path === '/health' && req.method === 'GET') {
          // Check schema and bindings without returning participant data.
          if (!env.TONY_EMAIL || !env.SARA_EMAIL || env.TONY_EMAIL === env.SARA_EMAIL) return fail(503, 'setup');
          await env.DB.prepare('SELECT ' + fields + ', author_id FROM review_choices WHERE 0').all();
          return json({ ok: true });
        }
        const current = participant(req, env);
        if (!current) return fail(403, 'account');
        if (path === '/' && req.method === 'GET') {
          return new Response(page, { headers: { ...headers, 'Content-Type': 'text/html; charset=utf-8' } });
        }
        if (path === '/api/state' && req.method === 'GET') {
          // Both participants can compare decisions. The write path still checks the active person.
          const { results } = await env.DB.prepare('SELECT ' + fields + ' FROM review_choices').all();
          return json({ person: current.person, records: results.map(record) });
        }
        if (path === '/api/choice' && req.method === 'PUT') return await save(req, env, current);
        return fail(404, 'route');
      } catch {
        return fail(503, 'unavailable');
      }
    },
  };
}
