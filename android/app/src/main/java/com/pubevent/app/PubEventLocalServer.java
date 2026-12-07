package com.pubevent.app;

import android.content.ContentValues;
import android.content.Context;
import android.content.res.AssetManager;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Lightweight embedded HTTP/1.1 server on 127.0.0.1 so PubEvent's WebView frontend
 * runs 100% offline against local Android SQLite storage with identical REST endpoints.
 */
public class PubEventLocalServer {

    private final Context context;
    private final PubEventDbHelper dbHelper;
    private final ExecutorService pool = Executors.newCachedThreadPool();
    private ServerSocket serverSocket;
    private volatile boolean running = false;
    private int port = 0;

    public PubEventLocalServer(Context context, PubEventDbHelper dbHelper) {
        this.context = context.getApplicationContext();
        this.dbHelper = dbHelper;
    }

    public synchronized int start() throws IOException {
        if (running) return port;
        SQLiteDatabase db = dbHelper.getWritableDatabase();
        TournamentEngine.seedDemoIfEmpty(db);

        serverSocket = new ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"));
        port = serverSocket.getLocalPort();
        running = true;

        Thread acceptThread = new Thread(new Runnable() {
            @Override
            public void run() {
                while (running) {
                    try {
                        final Socket client = serverSocket.accept();
                        pool.submit(new Runnable() {
                            @Override
                            public void run() {
                                handleClient(client);
                            }
                        });
                    } catch (IOException e) {
                        if (running) e.printStackTrace();
                    }
                }
            }
        }, "PubEventLocalHttp");
        acceptThread.setDaemon(true);
        acceptThread.start();
        return port;
    }

    public synchronized void stop() {
        running = false;
        if (serverSocket != null) {
            try { serverSocket.close(); } catch (IOException ignored) {}
        }
        pool.shutdownNow();
    }

    public int getPort() {
        return port;
    }

    private void handleClient(Socket socket) {
        try {
            socket.setSoTimeout(15000);
            BufferedInputStream in = new BufferedInputStream(socket.getInputStream());
            OutputStream out = socket.getOutputStream();

            String requestLine = readLine(in);
            if (requestLine == null || requestLine.isEmpty()) {
                socket.close();
                return;
            }
            String[] parts = requestLine.split(" ");
            if (parts.length < 2) {
                socket.close();
                return;
            }
            String method = parts[0].toUpperCase(Locale.US);
            String rawTarget = parts[1];

            int contentLength = 0;
            String reqToken = "";
            String line;
            while ((line = readLine(in)) != null && !line.isEmpty()) {
                int colon = line.indexOf(':');
                if (colon > 0) {
                    String hName = line.substring(0, colon).trim().toLowerCase(Locale.US);
                    String hVal = line.substring(colon + 1).trim();
                    if ("content-length".equals(hName)) {
                        try { contentLength = Integer.parseInt(hVal); } catch (NumberFormatException ignored) {}
                    } else if ("x-admin-token".equals(hName)) {
                        reqToken = hVal.trim();
                    }
                }
            }

            byte[] bodyBytes = new byte[0];
            if (contentLength > 0) {
                bodyBytes = new byte[contentLength];
                int readTotal = 0;
                while (readTotal < contentLength) {
                    int n = in.read(bodyBytes, readTotal, contentLength - readTotal);
                    if (n < 0) break;
                    readTotal += n;
                }
            }

            String path = rawTarget;
            String queryStr = "";
            int qIdx = rawTarget.indexOf('?');
            if (qIdx >= 0) {
                path = rawTarget.substring(0, qIdx);
                queryStr = rawTarget.substring(qIdx + 1);
            }

            if (path.startsWith("/api/")) {
                handleApi(method, path, queryStr, new String(bodyBytes, StandardCharsets.UTF_8), reqToken, out);
            } else {
                serveAsset(path, out);
            }
            out.flush();
            socket.close();
        } catch (Exception ignored) {
            try { socket.close(); } catch (IOException e2) {}
        }
    }

    private String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        int prev = -1;
        int b;
        while ((b = in.read()) != -1) {
            if (b == '\n') break;
            if (prev == '\r') buf.write('\r');
            if (b != '\r') buf.write(b);
            prev = b;
        }
        if (b == -1 && buf.size() == 0) return null;
        return new String(buf.toByteArray(), StandardCharsets.UTF_8);
    }

    private void sendResponse(OutputStream out, int code, String statusText, String contentType, byte[] data, String extraHeader) throws IOException {
        StringBuilder hdr = new StringBuilder();
        hdr.append("HTTP/1.1 ").append(code).append(' ').append(statusText).append("\r\n");
        hdr.append("Content-Type: ").append(contentType).append("\r\n");
        hdr.append("Content-Length: ").append(data.length).append("\r\n");
        hdr.append("Cache-Control: no-store\r\n");
        hdr.append("Connection: close\r\n");
        if (extraHeader != null && !extraHeader.isEmpty()) {
            hdr.append(extraHeader).append("\r\n");
        }
        hdr.append("\r\n");
        out.write(hdr.toString().getBytes(StandardCharsets.UTF_8));
        out.write(data);
    }

    private void sendJson(OutputStream out, int code, String json) throws IOException {
        sendResponse(out, code, code >= 400 ? "Error" : "OK", "application/json; charset=utf-8", json.getBytes(StandardCharsets.UTF_8), null);
    }

    private void serveAsset(String path, OutputStream out) throws IOException {
        String clean = URLDecoder.decode(path, "UTF-8");
        if (clean.startsWith("/")) clean = clean.substring(1);
        if (clean.isEmpty() || "index.html".equals(clean)) clean = "index.html";
        if (clean.contains("..")) {
            sendResponse(out, 403, "Forbidden", "text/plain", "Forbidden".getBytes(StandardCharsets.UTF_8), null);
            return;
        }
        AssetManager am = context.getAssets();
        byte[] data;
        try (InputStream is = am.open("web/" + clean)) {
            data = readAll(is);
        } catch (IOException e) {
            clean = "index.html";
            try (InputStream is = am.open("web/index.html")) {
                data = readAll(is);
            }
        }
        String ctype = "application/octet-stream";
        if (clean.endsWith(".html")) ctype = "text/html; charset=utf-8";
        else if (clean.endsWith(".css")) ctype = "text/css; charset=utf-8";
        else if (clean.endsWith(".js")) ctype = "application/javascript; charset=utf-8";
        else if (clean.endsWith(".json")) ctype = "application/manifest+json; charset=utf-8";
        else if (clean.endsWith(".svg")) ctype = "image/svg+xml";
        else if (clean.endsWith(".png")) ctype = "image/png";

        sendResponse(out, 200, "OK", ctype, data, null);
    }

    private static byte[] readAll(InputStream is) throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        byte[] tmp = new byte[8192];
        int n;
        while ((n = is.read(tmp)) != -1) buf.write(tmp, 0, n);
        return buf.toByteArray();
    }

    private Map<String, String> parseQuery(String queryStr) {
        Map<String, String> map = new HashMap<>();
        if (queryStr == null || queryStr.isEmpty()) return map;
        for (String pair : queryStr.split("&")) {
            int eq = pair.indexOf('=');
            if (eq > 0) {
                try {
                    map.put(URLDecoder.decode(pair.substring(0, eq), "UTF-8"), URLDecoder.decode(pair.substring(eq + 1), "UTF-8"));
                } catch (Exception ignored) {}
            }
        }
        return map;
    }

    private static String hashPin(String pin) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] digest = md.digest(("pubevent-pin:" + pin.trim()).getBytes(StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        for (byte b : digest) sb.append(String.format(Locale.US, "%02x", b));
        return sb.toString();
    }

    private static String generateToken() {
        byte[] bytes = new byte[24];
        new SecureRandom().nextBytes(bytes);
        StringBuilder sb = new StringBuilder();
        for (byte b : bytes) sb.append(String.format(Locale.US, "%02x", b));
        return sb.toString();
    }

    private static void requireAdmin(SQLiteDatabase db, long tid, String reqToken) {
        Cursor c = db.rawQuery("SELECT admin_token FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
        if (!c.moveToFirst()) {
            c.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String stored = c.getString(0);
        c.close();
        if (stored == null || stored.isEmpty() || reqToken == null || !stored.equals(reqToken)) {
            throw new SecurityException("Hanya pembuat turnamen yang dapat mengubah data. Silakan masuk dengan PIN Pembuat.");
        }
    }

    private void handleApi(String method, String path, String queryStr, String bodyStr, String reqToken, OutputStream out) throws IOException {
        String cleanPath = path.length() > 1 && path.endsWith("/") ? path.substring(0, path.length() - 1) : path;
        Map<String, String> query = parseQuery(queryStr);
        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();
        try {
            JSONObject payload = (bodyStr != null && !bodyStr.trim().isEmpty()) ? new JSONObject(bodyStr) : new JSONObject();

            if ("GET".equals(method) && "/api/health".equals(cleanPath)) {
                sendJson(out, 200, "{\"ok\":true,\"service\":\"PubEvent-Android\"}");
                db.setTransactionSuccessful();
                return;
            }

            if ("GET".equals(method) && "/api/sports".equals(cleanPath)) {
                JSONObject wrap = new JSONObject();
                wrap.put("sports", TournamentEngine.getSportPresets());
                sendJson(out, 200, wrap.toString());
                db.setTransactionSuccessful();
                return;
            }

            if ("GET".equals(method) && "/api/tournaments".equals(cleanPath)) {
                JSONObject wrap = new JSONObject();
                wrap.put("tournaments", listTournamentsSummary(db));
                sendJson(out, 200, wrap.toString());
                db.setTransactionSuccessful();
                return;
            }

            if ("POST".equals(method) && "/api/tournaments".equals(cleanPath)) {
                JSONObject bundle = createTournament(db, payload);
                db.setTransactionSuccessful();
                sendJson(out, 201, bundle.toString());
                return;
            }

            Matcher mPub = Pattern.compile("^/api/public/([A-Za-z0-9_-]+)$").matcher(cleanPath);
            if ("GET".equals(method) && mPub.matches()) {
                String code = mPub.group(1).toUpperCase(Locale.US);
                Cursor c = db.rawQuery("SELECT id FROM tournaments WHERE UPPER(share_code) = ?", new String[]{code});
                if (!c.moveToFirst()) {
                    c.close();
                    sendJson(out, 404, "{\"error\":\"Kode turnamen publik tidak ditemukan\"}");
                    return;
                }
                long tid = c.getLong(0);
                c.close();
                JSONObject bundle = fetchBundle(db, tid, "");
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mUnlock = Pattern.compile("^/api/tournaments/(\\d+)/unlock$").matcher(cleanPath);
            if ("POST".equals(method) && mUnlock.matches()) {
                long tid = Long.parseLong(mUnlock.group(1));
                String pin = payload.optString("pin", "").trim();
                Cursor tc = db.rawQuery("SELECT admin_pin_hash, admin_token FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
                if (!tc.moveToFirst()) {
                    tc.close();
                    sendJson(out, 404, "{\"error\":\"Turnamen tidak ditemukan\"}");
                    return;
                }
                String pinHash = tc.getString(0);
                String tok = tc.getString(1);
                tc.close();
                if (pinHash == null || pinHash.isEmpty()) {
                    sendJson(out, 400, "{\"error\":\"Turnamen ini belum memiliki PIN Pembuat.\"}");
                    return;
                }
                if (pin.isEmpty() || !hashPin(pin).equals(pinHash)) {
                    sendJson(out, 403, "{\"error\":\"PIN Pembuat salah!\"}");
                    return;
                }
                if (tok == null || tok.isEmpty()) {
                    tok = generateToken();
                    ContentValues cv = new ContentValues();
                    cv.put("admin_token", tok);
                    db.update("tournaments", cv, "id = ?", new String[]{String.valueOf(tid)});
                }
                JSONObject bundle = fetchBundle(db, tid, tok);
                bundle.put("admin_token", tok);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mClaim = Pattern.compile("^/api/tournaments/(\\d+)/claim-pin$").matcher(cleanPath);
            if ("POST".equals(method) && mClaim.matches()) {
                long tid = Long.parseLong(mClaim.group(1));
                String pin = payload.optString("pin", "").trim();
                if (pin.length() < 4) {
                    sendJson(out, 400, "{\"error\":\"PIN Pembuat minimal 4 karakter\"}");
                    return;
                }
                Cursor tc = db.rawQuery("SELECT admin_pin_hash FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
                if (!tc.moveToFirst()) {
                    tc.close();
                    sendJson(out, 404, "{\"error\":\"Turnamen tidak ditemukan\"}");
                    return;
                }
                String pinHash = tc.getString(0);
                tc.close();
                if (pinHash != null && !pinHash.isEmpty()) {
                    sendJson(out, 403, "{\"error\":\"Turnamen ini sudah memiliki PIN Pembuat\"}");
                    return;
                }
                String tok = generateToken();
                ContentValues cv = new ContentValues();
                cv.put("admin_pin_hash", hashPin(pin));
                cv.put("admin_token", tok);
                db.update("tournaments", cv, "id = ?", new String[]{String.valueOf(tid)});
                JSONObject bundle = fetchBundle(db, tid, tok);
                bundle.put("admin_token", tok);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mPubReg = Pattern.compile("^/api/public/([A-Za-z0-9_-]+)/register$").matcher(cleanPath);
            if ("POST".equals(method) && mPubReg.matches()) {
                String code = mPubReg.group(1).toUpperCase(Locale.US);
                Cursor c = db.rawQuery("SELECT id, registration_open FROM tournaments WHERE UPPER(share_code) = ?", new String[]{code});
                if (!c.moveToFirst()) {
                    c.close();
                    sendJson(out, 404, "{\"error\":\"Kode turnamen tidak ditemukan\"}");
                    return;
                }
                long tid = c.getLong(0);
                boolean open = c.getInt(1) == 1;
                c.close();
                if (!open) {
                    sendJson(out, 403, "{\"error\":\"Pendaftaran tim untuk turnamen ini sedang ditutup\"}");
                    return;
                }
                String tName = payload.optString("team_name", "").trim();
                if (tName.isEmpty()) {
                    sendJson(out, 400, "{\"error\":\"Nama tim wajib diisi\"}");
                    return;
                }
                String sn = payload.optString("short_name", "").trim();
                if (sn.isEmpty()) sn = tName.substring(0, Math.min(3, tName.length()));
                sn = sn.toUpperCase(Locale.ROOT);
                ContentValues cv = new ContentValues();
                cv.put("tournament_id", tid);
                cv.put("team_name", tName);
                cv.put("short_name", sn);
                cv.put("color", payload.optString("color", "#10b981"));
                cv.put("coach", payload.optString("coach", ""));
                cv.put("contact", payload.optString("contact", ""));
                cv.put("players_json", payload.has("players") ? payload.getJSONArray("players").toString() : "[]");
                long regId = db.insertOrThrow("registrations", null, cv);
                db.setTransactionSuccessful();
                sendJson(out, 201, "{\"ok\":true,\"registration_id\":" + regId + "}");
                return;
            }

            Matcher mRegAct = Pattern.compile("^/api/registrations/(\\d+)/(approve|reject)$").matcher(cleanPath);
            if ("POST".equals(method) && mRegAct.matches()) {
                long regId = Long.parseLong(mRegAct.group(1));
                String action = mRegAct.group(2);
                Cursor rc = db.rawQuery("SELECT tournament_id, team_name, short_name, color, coach, players_json, status FROM registrations WHERE id = ?", new String[]{String.valueOf(regId)});
                if (!rc.moveToFirst()) {
                    rc.close();
                    sendJson(out, 404, "{\"error\":\"Pendaftaran tidak ditemukan\"}");
                    return;
                }
                long tid = rc.getLong(0);
                String tName = rc.getString(1);
                String sn = rc.getString(2);
                String col = rc.getString(3);
                String coach = rc.getString(4);
                String playersJson = rc.getString(5);
                String status = rc.getString(6);
                rc.close();
                requireAdmin(db, tid, reqToken);

                if ("reject".equals(action)) {
                    ContentValues u = new ContentValues();
                    u.put("status", "rejected");
                    db.update("registrations", u, "id = ?", new String[]{String.valueOf(regId)});
                } else if (!"approved".equals(status)) {
                    Cursor tc = db.rawQuery("SELECT format, num_groups FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
                    String fmt = "league"; int numG = 2;
                    if (tc.moveToFirst()) { fmt = tc.getString(0); numG = Math.max(2, tc.getInt(1)); }
                    tc.close();

                    Cursor cntC = db.rawQuery("SELECT COUNT(*) FROM teams WHERE tournament_id = ?", new String[]{String.valueOf(tid)});
                    int cnt = cntC.moveToFirst() ? cntC.getInt(0) : 0;
                    cntC.close();

                    String groupName = "group_knockout".equals(fmt) ? ("Grup " + (char) ('A' + (cnt % numG))) : "";
                    ContentValues tcv = new ContentValues();
                    tcv.put("tournament_id", tid);
                    tcv.put("name", tName);
                    tcv.put("short_name", sn);
                    tcv.put("color", col);
                    tcv.put("group_name", groupName);
                    tcv.put("seed", cnt + 1);
                    tcv.put("coach", coach);
                    long newTeamId = db.insertOrThrow("teams", null, tcv);

                    try {
                        JSONArray pArr = new JSONArray(playersJson);
                        for (int i = 0; i < pArr.length(); i++) {
                            JSONObject p = pArr.getJSONObject(i);
                            String pn = p.optString("name", "").trim();
                            if (pn.isEmpty()) continue;
                            ContentValues pcv = new ContentValues();
                            pcv.put("tournament_id", tid);
                            pcv.put("team_id", newTeamId);
                            pcv.put("name", pn);
                            if (!p.isNull("number") && !p.optString("number", "").isEmpty()) {
                                pcv.put("number", p.optInt("number"));
                            }
                            pcv.put("position", p.optString("position", ""));
                            db.insertOrThrow("players", null, pcv);
                        }
                    } catch (Exception ignored) {}

                    ContentValues u = new ContentValues();
                    u.put("status", "approved");
                    db.update("registrations", u, "id = ?", new String[]{String.valueOf(regId)});
                }
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mTour = Pattern.compile("^/api/tournaments/(\\d+)$").matcher(cleanPath);
            if (mTour.matches()) {
                long tid = Long.parseLong(mTour.group(1));
                if ("GET".equals(method)) {
                    JSONObject bundle = fetchBundle(db, tid, reqToken);
                    db.setTransactionSuccessful();
                    sendJson(out, 200, bundle.toString());
                    return;
                }
                if ("PATCH".equals(method)) {
                    requireAdmin(db, tid, reqToken);
                    ContentValues cv = new ContentValues();
                    String[] textCols = {"name", "sport", "status", "description", "location", "start_date", "organizer", "rules_text"};
                    for (String col : textCols) {
                        if (payload.has(col)) cv.put(col, payload.optString(col, ""));
                    }
                    String[] intCols = {"points_win", "points_draw", "points_loss", "rounds_multiplier", "num_groups", "advance_per_group", "third_place_match", "registration_open"};
                    for (String col : intCols) {
                        if (payload.has(col)) cv.put(col, payload.optInt(col));
                    }
                    if (cv.size() > 0) db.update("tournaments", cv, "id = ?", new String[]{String.valueOf(tid)});
                    JSONObject bundle = fetchBundle(db, tid, reqToken);
                    db.setTransactionSuccessful();
                    sendJson(out, 200, bundle.toString());
                    return;
                }
                if ("DELETE".equals(method)) {
                    requireAdmin(db, tid, reqToken);
                    int del = db.delete("tournaments", "id = ?", new String[]{String.valueOf(tid)});
                    if (del == 0) {
                        sendJson(out, 404, "{\"error\":\"Turnamen tidak ditemukan\"}");
                        return;
                    }
                    db.setTransactionSuccessful();
                    sendJson(out, 200, "{\"deleted\":true,\"id\":" + tid + "}");
                    return;
                }
            }

            Matcher mTeams = Pattern.compile("^/api/tournaments/(\\d+)/teams$").matcher(cleanPath);
            if ("POST".equals(method) && mTeams.matches()) {
                long tid = Long.parseLong(mTeams.group(1));
                requireAdmin(db, tid, reqToken);
                Cursor tc = db.rawQuery("SELECT format, num_groups FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
                if (!tc.moveToFirst()) {
                    tc.close();
                    sendJson(out, 404, "{\"error\":\"Turnamen tidak ditemukan\"}");
                    return;
                }
                String fmt = tc.getString(0);
                int numG = Math.max(2, tc.getInt(1));
                tc.close();

                Cursor cntC = db.rawQuery("SELECT COUNT(*) FROM teams WHERE tournament_id = ?", new String[]{String.valueOf(tid)});
                int existingCnt = cntC.moveToFirst() ? cntC.getInt(0) : 0;
                cntC.close();

                JSONArray items = payload.has("teams") ? payload.getJSONArray("teams") : new JSONArray().put(payload);
                JSONArray createdIds = new JSONArray();
                for (int i = 0; i < items.length(); i++) {
                    JSONObject item = items.getJSONObject(i);
                    String name = item.optString("name", "").trim();
                    if (name.isEmpty()) continue;
                    String sn = item.optString("short_name", "").trim();
                    if (sn.isEmpty()) sn = name.substring(0, Math.min(3, name.length()));
                    sn = sn.toUpperCase(Locale.ROOT);
                    String col = item.optString("color", "");
                    if (col.isEmpty()) col = TournamentEngine.pickPaletteColor(existingCnt + i);
                    String gn = item.optString("group_name", "");
                    if ("group_knockout".equals(fmt) && gn.isEmpty()) {
                        gn = "Grup " + (char) ('A' + ((existingCnt + i) % numG));
                    }
                    ContentValues cv = new ContentValues();
                    cv.put("tournament_id", tid);
                    cv.put("name", name);
                    cv.put("short_name", sn);
                    cv.put("color", col);
                    cv.put("group_name", gn);
                    cv.put("seed", existingCnt + i + 1);
                    cv.put("coach", item.optString("coach", ""));
                    createdIds.put(db.insertOrThrow("teams", null, cv));
                }
                if (createdIds.length() == 0) {
                    sendJson(out, 400, "{\"error\":\"Nama tim wajib diisi\"}");
                    return;
                }
                JSONObject resp = new JSONObject();
                resp.put("created_ids", createdIds);
                resp.put("bundle", fetchBundle(db, tid, reqToken));
                db.setTransactionSuccessful();
                sendJson(out, 201, resp.toString());
                return;
            }

            Matcher mTeam = Pattern.compile("^/api/teams/(\\d+)$").matcher(cleanPath);
            if (mTeam.matches()) {
                long teamId = Long.parseLong(mTeam.group(1));
                Cursor tc = db.rawQuery("SELECT tournament_id FROM teams WHERE id = ?", new String[]{String.valueOf(teamId)});
                if (!tc.moveToFirst()) {
                    tc.close();
                    sendJson(out, 404, "{\"error\":\"Tim tidak ditemukan\"}");
                    return;
                }
                long tid = tc.getLong(0);
                tc.close();
                requireAdmin(db, tid, reqToken);

                if ("PATCH".equals(method)) {
                    ContentValues cv = new ContentValues();
                    for (String col : new String[]{"name", "short_name", "color", "group_name", "coach"}) {
                        if (payload.has(col)) cv.put(col, payload.optString(col, ""));
                    }
                    if (payload.has("seed")) cv.put("seed", payload.optInt("seed"));
                    if (cv.size() > 0) db.update("teams", cv, "id = ?", new String[]{String.valueOf(teamId)});
                } else if ("DELETE".equals(method)) {
                    db.delete("teams", "id = ?", new String[]{String.valueOf(teamId)});
                }
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mPlayers = Pattern.compile("^/api/teams/(\\d+)/players$").matcher(cleanPath);
            if ("POST".equals(method) && mPlayers.matches()) {
                long teamId = Long.parseLong(mPlayers.group(1));
                Cursor tc = db.rawQuery("SELECT tournament_id FROM teams WHERE id = ?", new String[]{String.valueOf(teamId)});
                if (!tc.moveToFirst()) {
                    tc.close();
                    sendJson(out, 404, "{\"error\":\"Tim tidak ditemukan\"}");
                    return;
                }
                long tid = tc.getLong(0);
                tc.close();
                requireAdmin(db, tid, reqToken);

                String pname = payload.optString("name", "").trim();
                if (pname.isEmpty()) {
                    sendJson(out, 400, "{\"error\":\"Nama pemain wajib diisi\"}");
                    return;
                }
                ContentValues cv = new ContentValues();
                cv.put("tournament_id", tid);
                cv.put("team_id", teamId);
                cv.put("name", pname);
                String numStr = payload.optString("number", "").trim();
                if (!numStr.isEmpty()) cv.put("number", Integer.parseInt(numStr));
                cv.put("position", payload.optString("position", "").trim());
                db.insertOrThrow("players", null, cv);

                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 201, bundle.toString());
                return;
            }

            Matcher mPlayerDel = Pattern.compile("^/api/players/(\\d+)$").matcher(cleanPath);
            if ("DELETE".equals(method) && mPlayerDel.matches()) {
                long pid = Long.parseLong(mPlayerDel.group(1));
                Cursor pc = db.rawQuery("SELECT tournament_id FROM players WHERE id = ?", new String[]{String.valueOf(pid)});
                if (!pc.moveToFirst()) {
                    pc.close();
                    sendJson(out, 404, "{\"error\":\"Pemain tidak ditemukan\"}");
                    return;
                }
                long tid = pc.getLong(0);
                pc.close();
                requireAdmin(db, tid, reqToken);
                db.delete("players", "id = ?", new String[]{String.valueOf(pid)});
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mGen = Pattern.compile("^/api/tournaments/(\\d+)/generate$").matcher(cleanPath);
            if ("POST".equals(method) && mGen.matches()) {
                long tid = Long.parseLong(mGen.group(1));
                requireAdmin(db, tid, reqToken);
                JSONObject info = TournamentEngine.generateFixtures(db, tid, payload.optBoolean("shuffle_teams", false));
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                bundle.put("generation", info);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mAdv = Pattern.compile("^/api/tournaments/(\\d+)/advance-knockout$").matcher(cleanPath);
            if ("POST".equals(method) && mAdv.matches()) {
                long tid = Long.parseLong(mAdv.group(1));
                requireAdmin(db, tid, reqToken);
                JSONObject info = TournamentEngine.populateGroupKnockoutBracket(db, tid);
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                bundle.put("advancement", info);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mSched = Pattern.compile("^/api/tournaments/(\\d+)/auto-schedule$").matcher(cleanPath);
            if ("POST".equals(method) && mSched.matches()) {
                long tid = Long.parseLong(mSched.group(1));
                requireAdmin(db, tid, reqToken);
                List<String> venues = new ArrayList<>();
                String venuesRaw = payload.optString("venues", "");
                if (!venuesRaw.isEmpty()) {
                    for (String v : venuesRaw.split(",")) venues.add(v.trim());
                }
                JSONObject info = TournamentEngine.autoScheduleMatches(
                    db, tid,
                    payload.optString("start_date", ""),
                    payload.optString("start_time", "08:00"),
                    payload.optInt("slot_minutes", 60),
                    venues,
                    payload.optInt("matches_per_day", 0),
                    payload.optBoolean("only_unscheduled", false)
                );
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                bundle.put("schedule_result", info);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mDraw = Pattern.compile("^/api/tournaments/(\\d+)/draw-groups$").matcher(cleanPath);
            if ("POST".equals(method) && mDraw.matches()) {
                long tid = Long.parseLong(mDraw.group(1));
                requireAdmin(db, tid, reqToken);
                JSONObject assignments = payload.has("assignments") ? payload.optJSONObject("assignments") : null;
                JSONObject info = TournamentEngine.drawGroups(db, tid, assignments, payload.optBoolean("regenerate", true));
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                bundle.put("draw_result", info);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mExp = Pattern.compile("^/api/tournaments/(\\d+)/export$").matcher(cleanPath);
            if ("GET".equals(method) && mExp.matches()) {
                long tid = Long.parseLong(mExp.group(1));
                String type = query.containsKey("type") ? query.get("type") : "matches";
                String[] res = TournamentEngine.exportTournamentCsv(db, tid, type);
                db.setTransactionSuccessful();
                sendResponse(out, 200, "OK", "text/csv; charset=utf-8", res[1].getBytes(StandardCharsets.UTF_8), "Content-Disposition: attachment; filename=\"" + res[0] + "\"");
                return;
            }

            Matcher mMatch = Pattern.compile("^/api/matches/(\\d+)$").matcher(cleanPath);
            if ("PATCH".equals(method) && mMatch.matches()) {
                long mid = Long.parseLong(mMatch.group(1));
                Cursor mc = db.rawQuery("SELECT tournament_id FROM matches WHERE id = ?", new String[]{String.valueOf(mid)});
                if (!mc.moveToFirst()) {
                    mc.close();
                    sendJson(out, 404, "{\"error\":\"Pertandingan tidak ditemukan\"}");
                    return;
                }
                long tid = mc.getLong(0);
                mc.close();
                requireAdmin(db, tid, reqToken);
                TournamentEngine.recordMatchResult(db, mid, payload);
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mEvents = Pattern.compile("^/api/matches/(\\d+)/events$").matcher(cleanPath);
            if ("POST".equals(method) && mEvents.matches()) {
                long mid = Long.parseLong(mEvents.group(1));
                Cursor mc = db.rawQuery("SELECT tournament_id, home_team_id, away_team_id, home_score, away_score, status FROM matches WHERE id = ?", new String[]{String.valueOf(mid)});
                if (!mc.moveToFirst()) {
                    mc.close();
                    sendJson(out, 404, "{\"error\":\"Pertandingan tidak ditemukan\"}");
                    return;
                }
                long tid = mc.getLong(0);
                int hid = mc.isNull(1) ? 0 : mc.getInt(1);
                int aid = mc.isNull(2) ? 0 : mc.getInt(2);
                int hs = mc.isNull(3) ? 0 : mc.getInt(3);
                int as = mc.isNull(4) ? 0 : mc.getInt(4);
                String mStatus = mc.getString(5);
                mc.close();
                requireAdmin(db, tid, reqToken);

                int teamId = payload.optInt("team_id", 0);
                if (teamId != hid && teamId != aid) {
                    sendJson(out, 400, "{\"error\":\"Tim tidak valid untuk pertandingan ini\"}");
                    return;
                }
                String eventType = payload.optString("event_type", "goal");
                String pidStr = payload.isNull("player_id") ? "" : payload.optString("player_id", "").trim();
                Integer playerId = pidStr.isEmpty() ? null : Integer.parseInt(pidStr);
                String playerName = payload.optString("player_name", "").trim();
                if (playerId != null) {
                    Cursor pc = db.rawQuery("SELECT name FROM players WHERE id = ?", new String[]{String.valueOf(playerId)});
                    if (pc.moveToFirst()) playerName = pc.getString(0);
                    pc.close();
                }
                if (playerName.isEmpty()) playerName = "Pemain";

                ContentValues ev = new ContentValues();
                ev.put("tournament_id", tid);
                ev.put("match_id", mid);
                ev.put("team_id", teamId);
                if (playerId != null) ev.put("player_id", playerId);
                ev.put("player_name", playerName);
                ev.put("event_type", eventType);
                ev.put("minute", payload.optInt("minute", 0));
                ev.put("notes", payload.optString("notes", ""));
                db.insertOrThrow("match_events", null, ev);

                if (payload.optBoolean("update_score", false) && ("goal".equals(eventType) || "own_goal".equals(eventType))) {
                    boolean isHome = teamId == hid;
                    if ("goal".equals(eventType)) {
                        if (isHome) hs++; else as++;
                    } else {
                        if (isHome) as++; else hs++;
                    }
                    JSONObject upd = new JSONObject();
                    upd.put("home_score", hs);
                    upd.put("away_score", as);
                    upd.put("status", "scheduled".equals(mStatus) ? "live" : mStatus);
                    TournamentEngine.recordMatchResult(db, mid, upd);
                }

                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 201, bundle.toString());
                return;
            }

            Matcher mEvDel = Pattern.compile("^/api/events/(\\d+)$").matcher(cleanPath);
            if ("DELETE".equals(method) && mEvDel.matches()) {
                long evId = Long.parseLong(mEvDel.group(1));
                Cursor ec = db.rawQuery("SELECT tournament_id FROM match_events WHERE id = ?", new String[]{String.valueOf(evId)});
                if (!ec.moveToFirst()) {
                    ec.close();
                    sendJson(out, 404, "{\"error\":\"Kejadian tidak ditemukan\"}");
                    return;
                }
                long tid = ec.getLong(0);
                ec.close();
                requireAdmin(db, tid, reqToken);
                db.delete("match_events", "id = ?", new String[]{String.valueOf(evId)});
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mPolls = Pattern.compile("^/api/tournaments/(\\d+)/polls$").matcher(cleanPath);
            if ("POST".equals(method) && mPolls.matches()) {
                long tid = Long.parseLong(mPolls.group(1));
                requireAdmin(db, tid, reqToken);
                String title = payload.optString("title", "").trim();
                String pollType = payload.optString("poll_type", "custom");
                JSONArray optsIn = payload.has("options") ? payload.getJSONArray("options") : new JSONArray();

                if ("team".equals(pollType) && optsIn.length() == 0) {
                    if (title.isEmpty()) title = "Pilih Tim Favorit Turnamen";
                    Cursor tmC = db.rawQuery("SELECT name, color FROM teams WHERE tournament_id = ? ORDER BY name", new String[]{String.valueOf(tid)});
                    while (tmC.moveToNext()) {
                        JSONObject o = new JSONObject();
                        o.put("label", tmC.getString(0));
                        o.put("color", tmC.getString(1));
                        optsIn.put(o);
                    }
                    tmC.close();
                } else if ("player".equals(pollType) && optsIn.length() == 0) {
                    if (title.isEmpty()) title = "Voting Pemain Terbaik (MVP)";
                    JSONArray stats = TournamentEngine.computePlayerStats(db, tid);
                    for (int i = 0; i < Math.min(10, stats.length()); i++) {
                        JSONObject p = stats.getJSONObject(i);
                        JSONObject o = new JSONObject();
                        o.put("label", p.getString("player_name") + " (" + p.getString("team_short") + ")");
                        o.put("color", p.getString("team_color"));
                        optsIn.put(o);
                    }
                }
                if (title.isEmpty()) {
                    sendJson(out, 400, "{\"error\":\"Judul polling wajib diisi\"}");
                    return;
                }
                if (optsIn.length() < 2) {
                    sendJson(out, 400, "{\"error\":\"Minimal 2 pilihan diperlukan untuk membuat polling\"}");
                    return;
                }

                ContentValues pcv = new ContentValues();
                pcv.put("tournament_id", tid);
                pcv.put("title", title);
                pcv.put("poll_type", pollType);
                long pollId = db.insertOrThrow("polls", null, pcv);

                for (int i = 0; i < optsIn.length(); i++) {
                    Object raw = optsIn.get(i);
                    String lbl;
                    String col = TournamentEngine.pickPaletteColor(i);
                    if (raw instanceof JSONObject) {
                        lbl = ((JSONObject) raw).optString("label", "").trim();
                        String c = ((JSONObject) raw).optString("color", "");
                        if (!c.isEmpty()) col = c;
                    } else {
                        lbl = String.valueOf(raw).trim();
                    }
                    if (!lbl.isEmpty()) {
                        ContentValues ocv = new ContentValues();
                        ocv.put("poll_id", pollId);
                        ocv.put("label", lbl);
                        ocv.put("color", col);
                        db.insertOrThrow("poll_options", null, ocv);
                    }
                }
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 201, bundle.toString());
                return;
            }

            Matcher mVote = Pattern.compile("^/api/polls/(\\d+)/vote$").matcher(cleanPath);
            if ("POST".equals(method) && mVote.matches()) {
                long pollId = Long.parseLong(mVote.group(1));
                Cursor pc = db.rawQuery("SELECT tournament_id, is_open FROM polls WHERE id = ?", new String[]{String.valueOf(pollId)});
                if (!pc.moveToFirst()) {
                    pc.close();
                    sendJson(out, 404, "{\"error\":\"Polling tidak ditemukan\"}");
                    return;
                }
                long tid = pc.getLong(0);
                boolean isOpen = pc.getInt(1) == 1;
                pc.close();
                if (!isOpen) {
                    sendJson(out, 400, "{\"error\":\"Polling ini sudah ditutup\"}");
                    return;
                }
                long optionId = payload.optLong("option_id", 0);
                String voterToken = payload.optString("voter_token", "anon").trim();
                if (voterToken.isEmpty()) voterToken = "anon";

                Cursor vc = db.rawQuery("SELECT id FROM poll_votes WHERE poll_id = ? AND voter_token = ?", new String[]{String.valueOf(pollId), voterToken});
                boolean already = vc.moveToFirst();
                vc.close();
                if (already) {
                    sendJson(out, 400, "{\"error\":\"Anda sudah memberikan suara pada polling ini\"}");
                    return;
                }
                ContentValues vcv = new ContentValues();
                vcv.put("poll_id", pollId);
                vcv.put("option_id", optionId);
                vcv.put("voter_token", voterToken);
                db.insertOrThrow("poll_votes", null, vcv);
                db.execSQL("UPDATE poll_options SET votes = votes + 1 WHERE id = ? AND poll_id = ?", new Object[]{optionId, pollId});

                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            Matcher mPoll = Pattern.compile("^/api/polls/(\\d+)$").matcher(cleanPath);
            if (mPoll.matches()) {
                long pollId = Long.parseLong(mPoll.group(1));
                Cursor pc = db.rawQuery("SELECT tournament_id FROM polls WHERE id = ?", new String[]{String.valueOf(pollId)});
                if (!pc.moveToFirst()) {
                    pc.close();
                    sendJson(out, 404, "{\"error\":\"Polling tidak ditemukan\"}");
                    return;
                }
                long tid = pc.getLong(0);
                pc.close();
                requireAdmin(db, tid, reqToken);
                if ("PATCH".equals(method) && payload.has("is_open")) {
                    ContentValues cv = new ContentValues();
                    cv.put("is_open", payload.optBoolean("is_open", true) ? 1 : 0);
                    db.update("polls", cv, "id = ?", new String[]{String.valueOf(pollId)});
                } else if ("DELETE".equals(method)) {
                    db.delete("polls", "id = ?", new String[]{String.valueOf(pollId)});
                }
                JSONObject bundle = fetchBundle(db, tid, reqToken);
                db.setTransactionSuccessful();
                sendJson(out, 200, bundle.toString());
                return;
            }

            sendJson(out, 404, "{\"error\":\"Endpoint tidak ditemukan\"}");
        } catch (SecurityException se) {
            JSONObject err = new JSONObject();
            try { err.put("error", se.getMessage()); } catch (Exception ignored) {}
            sendJson(out, 403, err.toString());
        } catch (IllegalArgumentException iae) {
            JSONObject err = new JSONObject();
            try { err.put("error", iae.getMessage()); } catch (Exception ignored) {}
            sendJson(out, 400, err.toString());
        } catch (Exception ex) {
            JSONObject err = new JSONObject();
            try { err.put("error", "Kesalahan internal: " + ex.getMessage()); } catch (Exception ignored) {}
            sendJson(out, 500, err.toString());
        } finally {
            if (db.inTransaction()) db.endTransaction();
        }
    }

    private JSONArray listTournamentsSummary(SQLiteDatabase db) throws Exception {
        JSONArray arr = new JSONArray();
        Cursor c = db.rawQuery(
            "SELECT t.*, " +
            "(SELECT COUNT(*) FROM teams tm WHERE tm.tournament_id = t.id) AS team_count, " +
            "(SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status != 'bye') AS match_count, " +
            "(SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status = 'finished') AS finished_count, " +
            "(SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status = 'live') AS live_count " +
            "FROM tournaments t ORDER BY t.id DESC",
            null
        );
        while (c.moveToNext()) arr.put(cursorRowToJson(c));
        c.close();
        return arr;
    }

    private JSONObject createTournament(SQLiteDatabase db, JSONObject payload) throws Exception {
        String name = payload.optString("name", "").trim();
        if (name.isEmpty()) throw new IllegalArgumentException("Nama turnamen wajib diisi");
        String sport = payload.optString("sport", "Sepak Bola").trim();
        String fmt = payload.optString("format", "league");
        JSONObject presets = TournamentEngine.getSportPresets();
        JSONObject preset = presets.has(sport) ? presets.getJSONObject(sport) : presets.getJSONObject("Sepak Bola");

        String shareCode = TournamentEngine.generateShareCode(8);
        int numGroups = Math.max(2, Math.min(8, payload.optInt("num_groups", 2)));
        String adminPin = payload.optString("admin_pin", "").trim();
        String adminPinHash = adminPin.isEmpty() ? "" : hashPin(adminPin);
        String adminToken = generateToken();

        ContentValues cv = new ContentValues();
        cv.put("name", name);
        cv.put("sport", sport);
        cv.put("format", fmt);
        cv.put("status", payload.optString("status", "active"));
        cv.put("description", payload.optString("description", "").trim());
        cv.put("location", payload.optString("location", "").trim());
        cv.put("start_date", payload.optString("start_date", "").trim());
        cv.put("organizer", payload.optString("organizer", "").trim());
        cv.put("points_win", payload.optInt("points_win", preset.getInt("points_win")));
        cv.put("points_draw", payload.optInt("points_draw", preset.getInt("points_draw")));
        cv.put("points_loss", payload.optInt("points_loss", preset.getInt("points_loss")));
        cv.put("rounds_multiplier", Math.max(1, Math.min(2, payload.optInt("rounds_multiplier", 1))));
        cv.put("num_groups", numGroups);
        cv.put("advance_per_group", Math.max(1, Math.min(4, payload.optInt("advance_per_group", 2))));
        cv.put("third_place_match", payload.optBoolean("third_place_match", true) ? 1 : 0);
        cv.put("rules_text", payload.optString("rules_text", "").trim());
        cv.put("share_code", shareCode);
        cv.put("admin_pin_hash", adminPinHash);
        cv.put("admin_token", adminToken);

        long tid = db.insertOrThrow("tournaments", null, cv);

        JSONArray initTeams = payload.has("teams") ? payload.getJSONArray("teams") : new JSONArray();
        for (int i = 0; i < initTeams.length(); i++) {
            Object raw = initTeams.get(i);
            String tName = (raw instanceof JSONObject) ? ((JSONObject) raw).optString("name", "").trim() : String.valueOf(raw).trim();
            if (tName.isEmpty()) continue;
            String sn = tName.substring(0, Math.min(3, tName.length())).toUpperCase(Locale.ROOT);
            String grp = "group_knockout".equals(fmt) ? ("Grup " + (char) ('A' + (i % numGroups))) : "";
            ContentValues tcv = new ContentValues();
            tcv.put("tournament_id", tid);
            tcv.put("name", tName);
            tcv.put("short_name", sn);
            tcv.put("color", TournamentEngine.pickPaletteColor(i));
            tcv.put("group_name", grp);
            tcv.put("seed", i + 1);
            db.insertOrThrow("teams", null, tcv);
        }

        if (payload.optBoolean("auto_generate", false) && initTeams.length() >= 2) {
            TournamentEngine.generateFixtures(db, tid, payload.optBoolean("shuffle_teams", false));
        }

        JSONObject bundle = fetchBundle(db, tid, adminToken);
        bundle.put("admin_token", adminToken);
        return bundle;
    }

    private JSONObject fetchBundle(SQLiteDatabase db, long tid, String reqToken) throws Exception {
        Cursor tc = db.rawQuery("SELECT * FROM tournaments WHERE id = ?", new String[]{String.valueOf(tid)});
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String storedToken = "";
        int tokIdx = tc.getColumnIndex("admin_token");
        if (tokIdx >= 0) storedToken = tc.getString(tokIdx);
        boolean isAdmin = reqToken != null && !reqToken.isEmpty() && storedToken != null && storedToken.equals(reqToken);
        JSONObject tournament = cursorRowToJson(tc);
        tc.close();

        JSONArray players = new JSONArray();
        Map<Integer, JSONArray> playersByTeam = new HashMap<>();
        Cursor pc = db.rawQuery("SELECT * FROM players WHERE tournament_id = ? ORDER BY team_id ASC, number ASC, name ASC", new String[]{String.valueOf(tid)});
        while (pc.moveToNext()) {
            JSONObject p = cursorRowToJson(pc);
            players.put(p);
            int teamId = p.getInt("team_id");
            if (!playersByTeam.containsKey(teamId)) playersByTeam.put(teamId, new JSONArray());
            playersByTeam.get(teamId).put(p);
        }
        pc.close();

        JSONArray teams = new JSONArray();
        Map<Integer, JSONObject> teamMap = new HashMap<>();
        Cursor tmc = db.rawQuery("SELECT * FROM teams WHERE tournament_id = ? ORDER BY group_name ASC, seed ASC, id ASC", new String[]{String.valueOf(tid)});
        while (tmc.moveToNext()) {
            JSONObject tm = cursorRowToJson(tmc);
            int teamId = tm.getInt("id");
            tm.put("players", playersByTeam.containsKey(teamId) ? playersByTeam.get(teamId) : new JSONArray());
            teams.put(tm);
            teamMap.put(teamId, tm);
        }
        tmc.close();

        Map<Integer, JSONArray> eventsByMatch = new HashMap<>();
        Cursor ec = db.rawQuery(
            "SELECT e.*, COALESCE(p.name, e.player_name) AS display_player_name FROM match_events e LEFT JOIN players p ON p.id = e.player_id WHERE e.tournament_id = ? ORDER BY e.minute ASC, e.id ASC",
            new String[]{String.valueOf(tid)}
        );
        while (ec.moveToNext()) {
            JSONObject ev = cursorRowToJson(ec);
            int mid = ev.getInt("match_id");
            if (!eventsByMatch.containsKey(mid)) eventsByMatch.put(mid, new JSONArray());
            eventsByMatch.get(mid).put(ev);
        }
        ec.close();

        JSONArray matches = new JSONArray();
        Cursor mc = db.rawQuery(
            "SELECT * FROM matches WHERE tournament_id = ? ORDER BY CASE stage WHEN 'group' THEN 1 WHEN 'league' THEN 1 WHEN 'knockout' THEN 2 WHEN 'third_place' THEN 3 ELSE 4 END, round_number ASC, group_name ASC, match_order ASC, id ASC",
            new String[]{String.valueOf(tid)}
        );
        while (mc.moveToNext()) {
            JSONObject m = cursorRowToJson(mc);
            int mid = m.getInt("id");
            JSONObject h = m.isNull("home_team_id") ? null : teamMap.get(m.getInt("home_team_id"));
            JSONObject a = m.isNull("away_team_id") ? null : teamMap.get(m.getInt("away_team_id"));
            m.put("home_team", h != null ? teamSummary(h) : JSONObject.NULL);
            m.put("away_team", a != null ? teamSummary(a) : JSONObject.NULL);
            m.put("events", eventsByMatch.containsKey(mid) ? eventsByMatch.get(mid) : new JSONArray());
            matches.put(m);
        }
        mc.close();

        String fmt = tournament.getString("format");
        JSONObject standings = ("league".equals(fmt) || "group_knockout".equals(fmt))
            ? TournamentEngine.computeStandings(db, tid) : new JSONObject();
        JSONArray playerStats = TournamentEngine.computePlayerStats(db, tid);

        JSONArray regs = new JSONArray();
        Cursor rc = db.rawQuery(
            "SELECT * FROM registrations WHERE tournament_id = ? ORDER BY CASE status WHEN 'pending' THEN 1 WHEN 'approved' THEN 2 ELSE 3 END, id DESC",
            new String[]{String.valueOf(tid)}
        );
        while (rc.moveToNext()) {
            JSONObject r = cursorRowToJson(rc);
            try { r.put("players", new JSONArray(r.optString("players_json", "[]"))); }
            catch (Exception e) { r.put("players", new JSONArray()); }
            regs.put(r);
        }
        rc.close();

        JSONArray polls = new JSONArray();
        Cursor plc = db.rawQuery("SELECT * FROM polls WHERE tournament_id = ? ORDER BY id DESC", new String[]{String.valueOf(tid)});
        while (plc.moveToNext()) {
            JSONObject p = cursorRowToJson(plc);
            long pollId = p.getLong("id");
            JSONArray opts = new JSONArray();
            int totalVotes = 0;
            Cursor oc = db.rawQuery("SELECT * FROM poll_options WHERE poll_id = ? ORDER BY votes DESC, id ASC", new String[]{String.valueOf(pollId)});
            while (oc.moveToNext()) {
                JSONObject o = cursorRowToJson(oc);
                totalVotes += o.getInt("votes");
                opts.put(o);
            }
            oc.close();
            p.put("options", opts);
            p.put("total_votes", totalVotes);
            polls.put(p);
        }
        plc.close();

        JSONObject bundle = new JSONObject();
        bundle.put("tournament", tournament);
        bundle.put("is_admin", isAdmin);
        bundle.put("teams", teams);
        bundle.put("players", players);
        bundle.put("matches", matches);
        bundle.put("standings", standings);
        bundle.put("player_stats", playerStats);
        bundle.put("registrations", regs);
        bundle.put("polls", polls);
        return bundle;
    }

    private static JSONObject teamSummary(JSONObject t) throws Exception {
        JSONObject o = new JSONObject();
        o.put("id", t.getInt("id"));
        o.put("name", t.getString("name"));
        String sn = t.optString("short_name", "");
        if (sn.isEmpty()) sn = t.getString("name").substring(0, Math.min(3, t.getString("name").length())).toUpperCase(Locale.ROOT);
        o.put("short_name", sn);
        o.put("color", t.optString("color", "#10b981"));
        return o;
    }

    private static JSONObject cursorRowToJson(Cursor c) throws Exception {
        JSONObject o = new JSONObject();
        int cols = c.getColumnCount();
        for (int i = 0; i < cols; i++) {
            String name = c.getColumnName(i);
            if ("admin_token".equals(name)) continue;
            if ("admin_pin_hash".equals(name)) {
                String ph = c.getString(i);
                o.put("has_pin", ph != null && !ph.isEmpty());
                continue;
            }
            switch (c.getType(i)) {
                case Cursor.FIELD_TYPE_NULL: o.put(name, JSONObject.NULL); break;
                case Cursor.FIELD_TYPE_INTEGER: o.put(name, c.getLong(i)); break;
                case Cursor.FIELD_TYPE_FLOAT: o.put(name, c.getDouble(i)); break;
                default: o.put(name, c.getString(i)); break;
            }
        }
        return o;
    }
}
