/**
 * Oura Webhook Worker
 *
 * Receives webhook notifications from Oura when new sleep data is available,
 * then shifts Google Calendar events based on actual wake time.
 */

// Sleep event names to identify wake time events
export const SLEEP_EVENT_NAMES = ['sleep', 'wake', 'wakeup', 'wake up', 'bedtime'];

// Prayer times - these are fixed based on sun position and should never shift
export const PRAYER_EVENT_NAMES = ['fajr', 'dhuhr', 'asr', 'maghrib', 'isha', 'prayer', 'salah', 'salat'];

export default {
  // Cron fallback: runs even if Oura's webhook never arrives
  async scheduled(event, env, ctx) {
    ctx.waitUntil(processCalendarShift(env));
  },

  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // Health check
    if (url.pathname === '/health') {
      return Response.json({
        status: 'ok',
        timestamp: new Date().toISOString()
      });
    }

    // Webhook endpoint
    if (url.pathname === '/webhook/oura') {
      if (request.method === 'GET') {
        return handleVerification(request, env);
      }
      if (request.method === 'POST') {
        return handleWebhook(request, env, ctx);
      }
    }

    // Manual trigger for testing
    if (url.pathname === '/trigger' && request.method === 'POST') {
      ctx.waitUntil(processCalendarShift(env));
      return Response.json({ status: 'triggered' });
    }

    // Manual shift (allow negative offset) for recovery
    if (url.pathname === '/shift' && request.method === 'POST') {
      let body = {};
      try {
        body = await request.json();
      } catch (_) {
        // ignore parse errors, fall back to query params
      }

      const offsetParam = body.offset ?? body.offsetMinutes ?? url.searchParams.get('offset');
      const dateParam = body.date ?? url.searchParams.get('date');
      const beforeTime = body.before ?? body.beforeTime ?? url.searchParams.get('before');

      const offset = Number(offsetParam);
      if (!Number.isFinite(offset)) {
        return Response.json({ error: 'offset (minutes) required' }, { status: 400 });
      }

      ctx.waitUntil(processCalendarShift(env, offset, dateParam, beforeTime));
      return Response.json({ status: 'processing', offsetMinutes: offset, date: dateParam || 'today', before: beforeTime });
    }

    // Diagnostic endpoint - shows what would happen without making changes
    if (url.pathname === '/debug') {
      return await handleDebug(env, url.searchParams.get('date'));
    }

    // Google OAuth flow
    if (url.pathname === '/auth/google') {
      const redirectUri = `${url.origin}/auth/google/callback`;
      const authUrl = new URL('https://accounts.google.com/o/oauth2/v2/auth');
      authUrl.searchParams.set('client_id', env.GOOGLE_CLIENT_ID);
      authUrl.searchParams.set('redirect_uri', redirectUri);
      authUrl.searchParams.set('response_type', 'code');
      authUrl.searchParams.set('scope', 'https://www.googleapis.com/auth/calendar');
      authUrl.searchParams.set('access_type', 'offline');
      authUrl.searchParams.set('prompt', 'consent');
      return Response.redirect(authUrl.toString(), 302);
    }

    // Oura OAuth flow
    if (url.pathname === '/auth/oura') {
      const redirectUri = `${url.origin}/auth/oura/callback`;
      const authUrl = new URL('https://cloud.ouraring.com/oauth/authorize');
      authUrl.searchParams.set('client_id', env.OURA_CLIENT_ID);
      authUrl.searchParams.set('redirect_uri', redirectUri);
      authUrl.searchParams.set('response_type', 'code');
      authUrl.searchParams.set('scope', 'personal daily');
      return Response.redirect(authUrl.toString(), 302);
    }

    if (url.pathname === '/auth/oura/callback') {
      const code = url.searchParams.get('code');
      if (!code) {
        return new Response('Missing code', { status: 400 });
      }

      const redirectUri = `${url.origin}/auth/oura/callback`;
      const response = await fetch('https://api.ouraring.com/oauth/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({
          grant_type: 'authorization_code',
          code,
          client_id: env.OURA_CLIENT_ID,
          client_secret: env.OURA_CLIENT_SECRET,
          redirect_uri: redirectUri
        })
      });

      if (!response.ok) {
        const error = await response.text();
        return new Response(`Token exchange failed: ${error}`, { status: 500 });
      }

      const tokens = await response.json();
      if (tokens.expires_in) {
        tokens.expires_at = Date.now() / 1000 + tokens.expires_in;
      }

      await env.TOKENS.put('oura_token', JSON.stringify(tokens));
      return new Response('Oura authorized! You can close this window.', {
        headers: { 'Content-Type': 'text/html' }
      });
    }

    if (url.pathname === '/auth/google/callback') {
      const code = url.searchParams.get('code');
      if (!code) {
        return new Response('Missing code', { status: 400 });
      }

      const redirectUri = `${url.origin}/auth/google/callback`;
      const response = await fetch('https://oauth2.googleapis.com/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({
          code,
          client_id: env.GOOGLE_CLIENT_ID,
          client_secret: env.GOOGLE_CLIENT_SECRET,
          redirect_uri: redirectUri,
          grant_type: 'authorization_code'
        })
      });

      if (!response.ok) {
        const error = await response.text();
        return new Response(`Token exchange failed: ${error}`, { status: 500 });
      }

      const tokens = await response.json();
      const tokenData = {
        access_token: tokens.access_token,
        refresh_token: tokens.refresh_token,
        expiry_date: Date.now() + (tokens.expires_in * 1000)
      };

      await env.TOKENS.put('google_token', JSON.stringify(tokenData));
      return new Response('Google Calendar authorized! You can close this window.', {
        headers: { 'Content-Type': 'text/html' }
      });
    }

    return new Response('Not Found', { status: 404 });
  }
};

/**
 * Debug endpoint to diagnose calendar shift issues
 */
async function handleDebug(env, dateParam) {
  const debug = { timestamp: new Date().toISOString() };

  try {
    // Get Oura wake time
    const actualWake = await getOuraWakeTime(env, dateParam);
    debug.oura = {
      wakeTime: actualWake ? actualWake.toISOString() : null,
      error: actualWake ? null : 'Could not get wake time'
    };

    // Get Google access token
    const accessToken = await getGoogleAccessToken(env);
    debug.google = {
      hasToken: !!accessToken,
      error: accessToken ? null : 'Could not get access token'
    };

    if (accessToken) {
      // Get calendar info for timezone
      const calendarInfo = await getCalendarInfo(accessToken);
      const timeZone = calendarInfo.timeZone || 'America/New_York';
      const myEmail = calendarInfo.id;
      debug.timeZone = timeZone;

      // Show query params for debugging
      const { startStr, endStr, localDate } = getDayBoundariesInTimezone(timeZone, dateParam);
      debug.query = { timeMin: startStr, timeMax: endStr, localDate };
      debug.shiftDone = await env.TOKENS.get(`shift_done:${localDate}`, 'json');

      // Get today's events - also capture raw response for debugging
      const eventsResponse = await getTodaysEventsRaw(accessToken, timeZone, dateParam);
      debug.rawResponse = eventsResponse.raw;
      const events = eventsResponse.items;
      debug.events = {
        count: events.length,
        list: events.map(e => ({
          summary: e.summary || 'Untitled',
          start: e.start?.dateTime || e.start?.date,
          end: e.end?.dateTime || e.end?.date
        }))
      };

      // Find expected wake time
      const expectedWake = getExpectedWakeTime(events);
      debug.expectedWake = expectedWake ? expectedWake.toISOString() : null;

      if (actualWake && expectedWake) {
        const offsetMinutes = calculateOffset(actualWake, expectedWake);
        debug.offset = {
          minutes: offsetMinutes,
          wouldShift: offsetMinutes > 0
        };
        debug.wouldShift = [];
        debug.wouldSkip = [];

        for (const event of events) {
          const result = shouldSkipEvent(event, myEmail);
          if (result.skip) {
            debug.wouldSkip.push({ summary: event.summary, reason: result.reason });
          } else {
            debug.wouldShift.push({ summary: event.summary });
          }
        }
      }
    }
  } catch (error) {
    debug.error = error.message;
  }

  return Response.json(debug, { headers: { 'Content-Type': 'application/json' } });
}

/**
 * Handle Oura webhook verification challenge
 */
export function handleVerification(request, env) {
  const url = new URL(request.url);
  const challenge = url.searchParams.get('challenge');

  if (challenge) {
    console.log(`Verification challenge: ${challenge}`);
    return Response.json({ challenge });
  }

  return Response.json({ status: 'ready' });
}

/**
 * Handle incoming webhook notification
 */
export async function handleWebhook(request, env, ctx) {
  try {
    const data = await request.json();
    console.log('Webhook received:', JSON.stringify(data));

    const eventType = data.event_type;
    const dataType = data.data_type;

    // Only process sleep create events
    if (dataType === 'sleep' && eventType === 'create') {
      console.log('New sleep data detected! Processing calendar shift...');
      // Process in background so we can respond quickly
      ctx.waitUntil(processCalendarShift(env));
      return Response.json({ status: 'processing' });
    }

    return Response.json({
      status: 'ignored',
      reason: 'not sleep create event'
    });

  } catch (error) {
    console.error('Webhook error:', error);
    return Response.json({ error: error.message }, { status: 500 });
  }
}

/**
 * Main calendar shift logic
 */
async function processCalendarShift(env, manualOffsetMinutes = null, dateParam = null, beforeTime = null) {
  try {
    console.log('Starting calendar shift process...');

    // Determine offset
    let offsetMinutes = manualOffsetMinutes;
    let actualWake = null;

    if (offsetMinutes === null) {
      actualWake = await getOuraWakeTime(env, dateParam);
      if (!actualWake) {
        console.log('Could not get wake time from Oura');
        return;
      }
      console.log(`Actual wake time: ${actualWake.toISOString()}`);
    } else {
      console.log(`Manual offset provided: ${offsetMinutes} minutes`);
    }

    // Get Google Calendar service
    const accessToken = await getGoogleAccessToken(env);
    if (!accessToken) {
      console.log('Could not get Google access token');
      return;
    }

    // Get calendar info for timezone
    const calendarInfo = await getCalendarInfo(accessToken);
    const timeZone = calendarInfo.timeZone || 'America/New_York';
    const myEmail = calendarInfo.id;
    console.log(`Calendar timezone: ${timeZone}`);

    // Get events for target day
    const { localDate } = getDayBoundariesInTimezone(timeZone, dateParam);

    // Automatic runs (webhook/cron) must be idempotent and same-day only
    if (manualOffsetMinutes === null) {
      const alreadyDone = await env.TOKENS.get(`shift_done:${localDate}`);
      if (alreadyDone) {
        console.log(`Shift already completed for ${localDate} - skipping`);
        return;
      }
      if (!isWakeOnDate(actualWake, localDate, timeZone)) {
        console.log(`Wake time ${actualWake.toISOString()} is not from ${localDate} - ring not synced yet, skipping`);
        return;
      }
    }

    const events = await getTodaysEvents(accessToken, timeZone, dateParam);
    console.log(`Found ${events.length} events for ${localDate}`);

    // Find expected wake time from Sleep event
    const expectedWake = getExpectedWakeTime(events);
    if (offsetMinutes === null) {
      if (!expectedWake) {
        console.log('No Sleep event found to determine expected wake time');
        return;
      }
      console.log(`Expected wake time: ${expectedWake.toISOString()}`);
      offsetMinutes = calculateOffset(actualWake, expectedWake);
    }

    console.log(`Offset: ${offsetMinutes} minutes`);

    if (offsetMinutes <= 0 && manualOffsetMinutes === null) {
      console.log('Woke up on time or early - no shifting needed');
      await markShiftDone(env, localDate, { offsetMinutes, shifted: 0, skipped: 0 });
      return;
    }

    // Shift eligible events
    let shifted = 0;
    let skipped = 0;

    for (const event of events) {
      const summary = event.summary || 'Untitled';

      // Optional cutoff: only shift events before a given local time
      if (beforeTime && event.start?.dateTime) {
        const localStart = formatTimeInZone(event.start.dateTime, timeZone);
        if (localStart >= beforeTime) {
          console.log(`SKIP (after cutoff ${beforeTime}): ${summary}`);
          skipped++;
          continue;
        }
      }

      // Skip sleep events
      if (SLEEP_EVENT_NAMES.some(name => summary.toLowerCase().includes(name))) {
        console.log(`SKIP (sleep event): ${summary}`);
        skipped++;
        continue;
      }

      // Skip prayer times (fixed based on sun position)
      if (PRAYER_EVENT_NAMES.some(name => summary.toLowerCase().includes(name))) {
        console.log(`SKIP (prayer time): ${summary}`);
        skipped++;
        continue;
      }

      // Skip all-day events
      if (event.start?.date) {
        console.log(`SKIP (all-day): ${summary}`);
        skipped++;
        continue;
      }

      // Skip events with other attendees
      if (!isSoloEvent(event, myEmail)) {
        console.log(`SKIP (has attendees): ${summary}`);
        skipped++;
        continue;
      }

      // Shift the event
      if (event.start?.dateTime) {
        await shiftEvent(accessToken, event, offsetMinutes);
        console.log(`SHIFTED: ${summary}`);
        shifted++;
      }
    }

    console.log(`Done! Shifted: ${shifted}, Skipped: ${skipped}`);

    if (manualOffsetMinutes === null) {
      await markShiftDone(env, localDate, { offsetMinutes, shifted, skipped });
    }

  } catch (error) {
    console.error('Calendar shift error:', error);
  }
}

/**
 * Check if a wake time falls on the given local date in the calendar timezone
 */
export function isWakeOnDate(wakeTime, localDate, timeZone) {
  if (!wakeTime) return false;
  const wakeDate = wakeTime.toLocaleDateString('en-CA', { timeZone });
  return wakeDate === localDate;
}

/**
 * Record that the automatic shift ran for a given day (dedupes webhook + cron)
 */
async function markShiftDone(env, localDate, result) {
  await env.TOKENS.put(
    `shift_done:${localDate}`,
    JSON.stringify({ ...result, at: new Date().toISOString() }),
    { expirationTtl: 172800 }
  );
}

/**
 * Get wake time from Oura API
 */
async function getOuraWakeTime(env, dateParam = null) {
  const accessToken = await getOuraAccessToken(env);
  if (!accessToken) return null;

  const targetDate = dateParam ? new Date(`${dateParam}T00:00:00Z`) : new Date();
  const threeDaysAgo = new Date(targetDate);
  threeDaysAgo.setDate(targetDate.getDate() - 3);
  const tomorrow = new Date(targetDate);
  tomorrow.setDate(targetDate.getDate() + 1);

  const params = new URLSearchParams({
    start_date: threeDaysAgo.toISOString().split('T')[0],
    end_date: tomorrow.toISOString().split('T')[0] // Oura API end_date is exclusive
  });

  const response = await fetch(
    `https://api.ouraring.com/v2/usercollection/sleep?${params}`,
    {
      headers: { 'Authorization': `Bearer ${accessToken}` }
    }
  );

  if (!response.ok) {
    console.error('Oura API error:', await response.text());
    return null;
  }

  const data = await response.json();
  const sessions = data.data || [];

  if (sessions.length === 0) {
    console.log('No sleep sessions found');
    return null;
  }

  // Find sessions that ended today
  const targetStr = (dateParam || targetDate.toISOString().split('T')[0]);
  const targetSessions = sessions.filter(s =>
    s.bedtime_end?.startsWith(targetStr)
  );

  const latestSession = targetSessions.length > 0
    ? targetSessions.reduce((a, b) =>
        a.bedtime_end > b.bedtime_end ? a : b)
    : sessions.reduce((a, b) =>
        a.bedtime_end > b.bedtime_end ? a : b);

  if (latestSession.bedtime_end) {
    return new Date(latestSession.bedtime_end);
  }

  return null;
}

/**
 * Get Oura access token, refreshing if needed
 */
async function getOuraAccessToken(env) {
  const tokenData = await env.TOKENS.get('oura_token', 'json');
  if (!tokenData) {
    console.log('No Oura token in KV');
    return null;
  }

  // Check if expired
  if (tokenData.expires_at && Date.now() / 1000 > tokenData.expires_at) {
    console.log('Oura token expired, refreshing...');
    return await refreshOuraToken(env, tokenData);
  }

  return tokenData.access_token;
}

/**
 * Refresh Oura OAuth token
 */
async function refreshOuraToken(env, tokenData) {
  const response = await fetch('https://api.ouraring.com/oauth/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'refresh_token',
      refresh_token: tokenData.refresh_token,
      client_id: env.OURA_CLIENT_ID,
      client_secret: env.OURA_CLIENT_SECRET
    })
  });

  if (!response.ok) {
    console.error('Failed to refresh Oura token:', await response.text());
    return null;
  }

  const newToken = await response.json();
  if (!newToken.refresh_token) {
    newToken.refresh_token = tokenData.refresh_token;
  }
  if (newToken.expires_in) {
    newToken.expires_at = Date.now() / 1000 + newToken.expires_in;
  }

  await env.TOKENS.put('oura_token', JSON.stringify(newToken));
  return newToken.access_token;
}

/**
 * Get Google access token, refreshing if needed
 */
async function getGoogleAccessToken(env) {
  const tokenData = await env.TOKENS.get('google_token', 'json');
  if (!tokenData) {
    console.log('No Google token in KV');
    return null;
  }

  // Check if expired (with 5 min buffer)
  if (tokenData.expiry_date && Date.now() > tokenData.expiry_date - 300000) {
    console.log('Google token expired, refreshing...');
    return await refreshGoogleToken(env, tokenData);
  }

  return tokenData.access_token;
}

/**
 * Refresh Google OAuth token
 */
async function refreshGoogleToken(env, tokenData) {
  const response = await fetch('https://oauth2.googleapis.com/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'refresh_token',
      refresh_token: tokenData.refresh_token,
      client_id: env.GOOGLE_CLIENT_ID,
      client_secret: env.GOOGLE_CLIENT_SECRET
    })
  });

  if (!response.ok) {
    console.error('Failed to refresh Google token:', await response.text());
    return null;
  }

  const newToken = await response.json();
  const updated = {
    ...tokenData,
    access_token: newToken.access_token,
    expiry_date: Date.now() + (newToken.expires_in * 1000)
  };

  await env.TOKENS.put('google_token', JSON.stringify(updated));
  return updated.access_token;
}

/**
 * Get calendar info (email and timezone)
 * @param {string} accessToken - Google OAuth access token
 * @returns {Promise<{id: string, timeZone: string, summary: string}>} Calendar metadata
 */
async function getCalendarInfo(accessToken) {
  const response = await fetch(
    'https://www.googleapis.com/calendar/v3/calendars/primary',
    {
      headers: { 'Authorization': `Bearer ${accessToken}` }
    }
  );
  return response.json();
}

/**
 * Get start and end of day in a specific timezone
 * @param {string} timeZone - IANA timezone name (e.g., 'America/New_York')
 * @returns {{ startStr: string, endStr: string, localDate: string }} Day boundaries
 */
function getDayBoundariesInTimezone(timeZone, dateParam = null) {
  const base = dateParam ? new Date(`${dateParam}T12:00:00Z`) : new Date();

  // Get today's date in the target timezone (YYYY-MM-DD format)
  const localDate = dateParam || base.toLocaleDateString('en-CA', { timeZone });

  // Get timezone offset for the target timezone
  const formatter = new Intl.DateTimeFormat('en-US', {
    timeZone,
    hour: 'numeric',
    timeZoneName: 'shortOffset'
  });
  const parts = formatter.formatToParts(base);
  const offsetPart = parts.find(p => p.type === 'timeZoneName');
  // Convert "GMT-5" to "-05:00" format
  let offset = '+00:00';
  if (offsetPart) {
    const match = offsetPart.value.match(/GMT([+-]?)(\d+)?/);
    if (match) {
      const sign = match[1] || '+';
      const hours = match[2] ? match[2].padStart(2, '0') : '00';
      offset = `${sign}${hours}:00`;
    }
  }

  const startStr = `${localDate}T00:00:00${offset}`;
  const endStr = `${localDate}T23:59:59${offset}`;

  return { startStr, endStr, localDate };
}

/**
 * Get today's events from Google Calendar
 * @param {string} accessToken - Google OAuth access token
 * @param {string} [timeZone='America/New_York'] - IANA timezone name
 * @returns {Promise<Array<Object>>} Array of calendar events
 */
async function getTodaysEvents(accessToken, timeZone = 'America/New_York', dateParam = null) {
  const result = await getTodaysEventsRaw(accessToken, timeZone, dateParam);
  return result.items;
}

async function getTodaysEventsRaw(accessToken, timeZone = 'America/New_York', dateParam = null) {
  const { startStr, endStr } = getDayBoundariesInTimezone(timeZone, dateParam);

  const params = new URLSearchParams({
    timeMin: startStr,
    timeMax: endStr,
    timeZone: timeZone,
    singleEvents: 'true',
    orderBy: 'startTime'
  });

  console.log('Fetching events with params:', Object.fromEntries(params));

  const response = await fetch(
    `https://www.googleapis.com/calendar/v3/calendars/primary/events?${params}`,
    {
      headers: { 'Authorization': `Bearer ${accessToken}` }
    }
  );

  const data = await response.json();
  console.log('Calendar API response:', JSON.stringify(data).slice(0, 500));
  return {
    items: data.items || [],
    raw: {
      status: response.status,
      summary: data.summary,
      error: data.error,
      itemCount: data.items?.length
    }
  };
}

/**
 * Get expected wake time from Sleep event
 */
export function getExpectedWakeTime(events) {
  for (const event of events) {
    const summary = (event.summary || '').toLowerCase();
    if (SLEEP_EVENT_NAMES.some(name => summary.includes(name))) {
      if (event.end?.dateTime) {
        return new Date(event.end.dateTime);
      }
    }
  }
  return null;
}

/**
 * Check if event is solo (no other attendees)
 */
export function isSoloEvent(event, myEmail) {
  const attendees = event.attendees || [];
  if (attendees.length === 0) return true;

  const others = attendees.filter(a =>
    a.email !== myEmail && !a.self
  );
  return others.length === 0;
}

/**
 * Determine if an event should be skipped from shifting
 * Returns { skip: boolean, reason: string | null }
 */
export function shouldSkipEvent(event, myEmail) {
  const summary = event.summary || 'Untitled';
  const lowerSummary = summary.toLowerCase();

  // Skip sleep events
  if (SLEEP_EVENT_NAMES.some(name => lowerSummary.includes(name))) {
    return { skip: true, reason: 'sleep event' };
  }

  // Skip prayer times (fixed based on sun position)
  if (PRAYER_EVENT_NAMES.some(name => lowerSummary.includes(name))) {
    return { skip: true, reason: 'prayer time' };
  }

  // Skip all-day events
  if (event.start?.date) {
    return { skip: true, reason: 'all-day event' };
  }

  // Skip events with other attendees
  if (!isSoloEvent(event, myEmail)) {
    return { skip: true, reason: 'has attendees' };
  }

  // Skip events without dateTime (shouldn't happen if not all-day, but safety check)
  if (!event.start?.dateTime) {
    return { skip: true, reason: 'no start time' };
  }

  return { skip: false, reason: null };
}

/**
 * Calculate shifted times for an event
 */
export function calculateShiftedTimes(event, offsetMinutes) {
  const startDt = new Date(event.start.dateTime);
  const endDt = new Date(event.end.dateTime);

  startDt.setMinutes(startDt.getMinutes() + offsetMinutes);
  endDt.setMinutes(endDt.getMinutes() + offsetMinutes);

  return {
    start: { ...event.start, dateTime: startDt.toISOString() },
    end: { ...event.end, dateTime: endDt.toISOString() }
  };
}

/**
 * Calculate offset in minutes between actual and expected wake time
 */
export function calculateOffset(actualWake, expectedWake) {
  const offsetMs = actualWake.getTime() - expectedWake.getTime();
  return Math.round(offsetMs / 60000);
}

/**
 * Format a date-time string into HH:MM in a specific timezone
 */
function formatTimeInZone(dateTimeStr, timeZone) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    hour12: false,
    hour: '2-digit',
    minute: '2-digit'
  }).formatToParts(new Date(dateTimeStr));

  const hour = parts.find(p => p.type === 'hour')?.value || '00';
  const minute = parts.find(p => p.type === 'minute')?.value || '00';
  return `${hour}:${minute}`;
}

/**
 * Shift an event by given minutes
 */
async function shiftEvent(accessToken, event, offsetMinutes) {
  const startDt = new Date(event.start.dateTime);
  const endDt = new Date(event.end.dateTime);

  startDt.setMinutes(startDt.getMinutes() + offsetMinutes);
  endDt.setMinutes(endDt.getMinutes() + offsetMinutes);

  const updatedEvent = {
    ...event,
    start: { ...event.start, dateTime: startDt.toISOString() },
    end: { ...event.end, dateTime: endDt.toISOString() }
  };

  await fetch(
    `https://www.googleapis.com/calendar/v3/calendars/primary/events/${event.id}`,
    {
      method: 'PUT',
      headers: {
        'Authorization': `Bearer ${accessToken}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(updatedEvent)
    }
  );
}
