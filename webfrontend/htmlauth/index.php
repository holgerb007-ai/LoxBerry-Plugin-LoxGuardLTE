<?php
require_once "loxberry_system.php";
require_once "loxberry_web.php";

$version = LBSystem::pluginversion();
$L = LBSystem::readlanguage("language.ini");
$form = isset($_REQUEST['form']) ? $_REQUEST['form'] : 'status';
$cfgfile = "$lbpconfigdir/pluginconfig.json";
$statusfile = "$lbpdatadir/status.json";
$historyfile = "$lbpdatadir/history.jsonl";
$outbox = "$lbpdatadir/outbox";
$notice = "";
$MAX_RECIPIENTS = 100;
$PRIOS = array('kritisch', 'normal', 'info');
$BUILTIN = array('internet', 'miniserver', 'mqttgateway', 'healthcheck', 'voltage', 'modem', 'simcheck');

function h($s) { return htmlspecialchars((string)$s, ENT_QUOTES); }
function load_cfg($f) { $c = json_decode(@file_get_contents($f), true); return is_array($c) ? $c : array(); }
function save_cfg($f, $c) {
	$tmp = "$f.tmp";
	if (file_put_contents($tmp, json_encode($c, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)) === false) return false;
	return rename($tmp, $f);
}
function post($k, $d = "") { return isset($_POST[$k]) && !is_array($_POST[$k]) ? trim($_POST[$k]) : $d; }
function pa($k, $i, $d = "") { return isset($_POST[$k][$i]) ? trim($_POST[$k][$i]) : $d; }
function list_from($s) { return array_values(array_filter(array_map('trim', preg_split('/[\n,]+/', (string)$s)), 'strlen')); }
// groups as array(name, min_priority, can_ack); plain names (older configs) get full rights
function norm_groups($gs, $prios) {
	$out = array();
	foreach ((array)$gs as $g) {
		if (is_string($g)) $g = array('name' => $g);
		if (!is_array($g) || !isset($g['name']) || trim($g['name']) === '') continue;
		$out[] = array('name' => trim($g['name']),
			'min_priority' => isset($g['min_priority']) && in_array($g['min_priority'], $prios) ? $g['min_priority'] : 'info',
			'can_ack' => isset($g['can_ack']) ? (bool)$g['can_ack'] : true);
	}
	return $out;
}
function secs($v, $d) { return $v === '' ? $d : max(0, (int)$v); }
function drop_job($outbox, $job) {
	@mkdir($outbox, 0775, true);
	return file_put_contents("$outbox/" . time() . "-" . mt_rand(1000, 9999) . ".json", json_encode($job, JSON_UNESCAPED_UNICODE)) !== false;
}
// alarm fields shared by built-in and own alarms
function alarm_from_post($i, $prios) {
	$p = pa('a_priority', $i, 'normal');
	return array(
		'name' => pa('a_name', $i),
		'enabled' => isset($_POST['a_enabled'][$i]),
		'priority' => in_array($p, $prios) ? $p : 'normal',
		'confirm_seconds' => secs(pa('a_confirm', $i), 0),
		'stable_seconds' => secs(pa('a_stable', $i), 0),
		'cooldown_seconds' => secs(pa('a_cooldown', $i), 0),
		'reminder_seconds' => secs(pa('a_reminder', $i), 0),
		'sms' => isset($_POST['a_sms'][$i]),
		'clear_sms' => isset($_POST['a_clear_sms'][$i]),
		'groups' => list_from(pa('a_groups', $i)),
		'text' => pa('a_text', $i),
		'clear_text' => pa('a_clear_text', $i),
	);
}

// ------------------------------------------------------------------ SIM PIN store
// The PIN lives in sim_pin.enc (mode 600), encrypted with a key derived from this device's
// machine-id; same format as in loxguard.py. It is never shown in the web UI and never exported.
// This keeps it out of the config, exports and copies of the config folder; it cannot protect
// against someone with full access to this LoxBerry (the daemon needs the key on the device).
$pinfile = "$lbpconfigdir/sim_pin.enc";
function pin_key() {
	$mid = '';
	foreach (array('/etc/machine-id', '/var/lib/dbus/machine-id') as $f) {
		$mid = trim((string)@file_get_contents($f));
		if ($mid !== '') break;
	}
	return hash('sha256', "loxguardlte-sim-pin|$mid", true);
}
function pin_write($file, $pin) {
	$key = pin_key();
	$nonce = random_bytes(16);
	$ks = hash_hmac('sha256', $nonce . 'enc', $key, true);
	$ct = substr($pin, 0, 32) ^ substr($ks, 0, strlen($pin));
	$tag = substr(hash_hmac('sha256', $nonce . $ct, $key, true), 0, 16);
	$tmp = "$file.tmp";
	$old = umask(0077);
	$ok = file_put_contents($tmp, 'v1:' . base64_encode($nonce . $tag . $ct) . "\n") !== false;
	umask($old);
	if ($ok) @chmod($tmp, 0600);
	return $ok && rename($tmp, $file);
}
// state of the stored PIN: 'none', 'set' or 'unreadable' (e.g. config restored on another device)
function pin_state($file) {
	if (!is_file($file)) return 'none';
	$blob = trim((string)@file_get_contents($file));
	$raw = strpos($blob, 'v1:') === 0 ? base64_decode(substr($blob, 3), true) : false;
	if ($raw === false || strlen($raw) < 33) return 'unreadable';
	$key = pin_key();
	$nonce = substr($raw, 0, 16); $tag = substr($raw, 16, 16); $ct = substr($raw, 32);
	if (!hash_equals(substr(hash_hmac('sha256', $nonce . $ct, $key, true), 0, 16), $tag)) return 'unreadable';
	$pin = $ct ^ substr(hash_hmac('sha256', $nonce . 'enc', $key, true), 0, strlen($ct));
	return preg_match('/^\d{4,8}$/', $pin) ? 'set' : 'unreadable';
}
function clean_pin($v) { return substr(preg_replace('/\D/', '', (string)$v), 0, 8); }
// up to 0.4.0-beta.11 the PIN was kept in plain text in pluginconfig.json (and old exports)
function migrate_pin(&$cfg, $cfgfile, $pinfile) {
	if (!isset($cfg['modem']) || !is_array($cfg['modem']) || !array_key_exists('pin', $cfg['modem'])) return;
	$pin = clean_pin($cfg['modem']['pin']);
	if ($pin !== '' && !is_file($pinfile)) pin_write($pinfile, $pin);
	unset($cfg['modem']['pin']);
	save_cfg($cfgfile, $cfg);
	$bak = load_cfg("$cfgfile.bak");
	if (isset($bak['modem']) && is_array($bak['modem']) && array_key_exists('pin', $bak['modem'])) {
		unset($bak['modem']['pin']);
		save_cfg("$cfgfile.bak", $bak);
	}
}

$cfg = load_cfg($cfgfile);
migrate_pin($cfg, $cfgfile, $pinfile);
$notice_err = false;

// ------------------------------------------------------------------ config export / import
// Export: the saved pluginconfig.json in a small wrapper, as a JSON download (before any output)
if (isset($_GET['export'])) {
	// the SIM PIN is never exported (it is not in $cfg; make sure anyway)
	if (isset($cfg['modem']) && is_array($cfg['modem'])) unset($cfg['modem']['pin']);
	$out = array('plugin' => 'loxguardlte', 'version' => $version, 'exported' => date('c'), 'config' => $cfg);
	header('Content-Type: application/json; charset=utf-8');
	header('Content-Disposition: attachment; filename="loxguardlte-config-' . date('Ymd-His') . '.json"');
	header('Cache-Control: no-store');
	echo json_encode($out, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
	exit;
}
// Import: returns the config to save, or an error key from [IO]
$CFG_OBJECTS = array('checks', 'builtin', 'messages', 'limits', 'ack', 'mqtt', 'modem', 'simcheck');
$CFG_LISTS = array('alarms', 'recipients', 'groups');
function is_list_arr($a) { return is_array($a) && ($a === array() || array_keys($a) === range(0, count($a) - 1)); }
function import_cfg($raw, &$err) {
	global $CFG_OBJECTS, $CFG_LISTS, $LANGS;
	$j = json_decode($raw, true);
	if (!is_array($j) || is_list_arr($j)) { $err = 'IO.ERR_JSON'; return null; }
	if (isset($j['plugin'])) {
		if ($j['plugin'] !== 'loxguardlte' || !isset($j['config']) || !is_array($j['config'])) { $err = 'IO.ERR_PLUGIN'; return null; }
		$j = $j['config'];
	}
	$out = array();
	foreach ($CFG_OBJECTS as $k) {
		if (!array_key_exists($k, $j)) continue;
		if (!is_array($j[$k]) || ($j[$k] !== array() && is_list_arr($j[$k]))) { $err = 'IO.ERR_CONTENT'; return null; }
		$out[$k] = $j[$k] === array() ? new stdClass() : $j[$k];
	}
	foreach ($CFG_LISTS as $k) {
		if (!array_key_exists($k, $j)) continue;
		if (!is_list_arr($j[$k])) { $err = 'IO.ERR_CONTENT'; return null; }
		foreach ($j[$k] as $e) {
			// groups may be plain names (older configs), everything else must be objects
			if (!(is_array($e) && !is_list_arr($e)) && !($k === 'groups' && is_string($e))) { $err = 'IO.ERR_CONTENT'; return null; }
		}
		$out[$k] = $j[$k];
	}
	if (isset($j['language'])) $out['language'] = in_array($j['language'], $LANGS, true) ? $j['language'] : 'auto';
	if (!$out) { $err = 'IO.ERR_CONTENT'; return null; }
	return $out;
}

// SMS texts (shared with the daemon): language from the settings, "auto" = LoxBerry language
$bindir = isset($lbpbindir) ? $lbpbindir : (defined('LBPBINDIR') ? LBPBINDIR : '/opt/loxberry/bin/plugins/loxguardlte');
$TEXTS = json_decode(@file_get_contents("$bindir/texts.json"), true);
if (!is_array($TEXTS)) $TEXTS = array();
$LANGS = array('auto', 'de', 'en');
function sms_lang($cfg, $TEXTS) {
	$l = isset($cfg['language']) ? $cfg['language'] : 'auto';
	if ($l === 'auto') $l = method_exists('LBSystem', 'lblanguage') ? substr(strtolower(LBSystem::lblanguage()), 0, 2) : 'de';
	return isset($TEXTS[$l]) ? $l : 'en';
}
// all default texts of all languages: such a saved value counts as "default" and is shown empty
$ALLDEF = array();
foreach ($TEXTS as $tl) foreach ($tl as $v) {
	if (is_string($v)) $ALLDEF[] = $v;
	else foreach ($v as $vv) $ALLDEF[] = $vv;
}
function own($v) { global $ALLDEF; return ($v === null || in_array($v, $ALLDEF, true)) ? '' : $v; }

// ------------------------------------------------------------------ actions
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
	$action = post('action');
	if ($action === 'settings') {
		$c = isset($cfg['checks']) ? $cfg['checks'] : array();
		$c['interval_seconds'] = max(10, (int)post('c_interval', 30));
		$c['suspect_interval_seconds'] = max(5, (int)post('c_suspect', 10));
		$c['tcp_targets'] = list_from(post('c_tcp'));
		$c['dns_names'] = list_from(post('c_dns'));
		$c['http_targets'] = list_from(post('c_http'));
		$c['use_miniserver_ping'] = post('c_ms_ping') === '1';
		$c['miniserver_host'] = post('c_ms_host', 'auto') !== '' ? post('c_ms_host', 'auto') : 'auto';
		$c['miniserver_heartbeat_seconds'] = max(0, (int)post('c_ms_hb', 0));
		$cfg['checks'] = $c;
		$cfg['messages']['prefix'] = post('m_prefix');
		$cfg['messages']['combined'] = post('m_combined');
		$cfg['limits']['max_events_per_hour'] = max(1, (int)post('l_events', 20));
		$cfg['limits']['dedupe_seconds'] = max(0, (int)post('l_dedupe', 300));
		$cfg['limits']['combine_seconds'] = max(0, (int)post('l_combine', 60));
		$cfg['ack']['enabled'] = post('ack_enabled') === '1';
		$cfg['ack']['keywords'] = list_from(strtoupper(post('ack_keywords', 'OK, QUITT')));
		$cfg['ack']['notify_others'] = post('ack_notify') === '1';
		$cfg['ack']['only_own'] = post('ack_only_own') === '1';
		$cfg['ack']['hint'] = post('ack_hint');
		$cfg['language'] = in_array(post('language'), $LANGS) ? post('language') : 'auto';
		$cfg['modem']['auto_enable'] = post('modem_auto') === '1';
		$cfg['modem']['sms_via_ps'] = post('modem_ps') === '1';
		// PIN: a new value replaces the stored one, the delete box removes it, empty keeps it
		$newpin = clean_pin(post('modem_pin'));
		$pin_ok = true;
		if ($newpin !== '') $pin_ok = pin_write($pinfile, $newpin);
		elseif (post('modem_pin_delete') === '1' && is_file($pinfile)) $pin_ok = @unlink($pinfile);
		unset($cfg['modem']['pin']);
		$smsc = preg_replace('/[^0-9+]/', '', post('modem_smsc'));
		$cfg['modem']['smsc'] = preg_match('/^\+?[0-9]{3,20}$/', $smsc) ? $smsc : '';
		$cfg['simcheck']['enabled'] = post('sim_enabled') === '1';
		$cfg['simcheck']['days'] = max(1, (int)post('sim_days', 28));
		$cfg['simcheck']['hour'] = min(23, max(0, (int)post('sim_hour', 10)));
		$simnr = preg_replace('/[^0-9+]/', '', post('sim_number'));
		$cfg['simcheck']['number'] = preg_match('/^\+?[0-9]{3,20}$/', $simnr) ? $simnr : '';
		$topic = trim(preg_replace('/[^A-Za-z0-9_\/-]/', '', post('mqtt_base', 'loxguard')), '/');
		$cfg['mqtt']['base_topic'] = $topic !== '' ? $topic : 'loxguard';
		$notice = save_cfg($cfgfile, $cfg) && $pin_ok ? $L['UI.SAVED'] : $L['UI.SAVE_ERROR'];
		$form = 'settings';
	} elseif ($action === 'recipients') {
		$out = array();
		$names = isset($_POST['r_name']) && is_array($_POST['r_name']) ? $_POST['r_name'] : array();
		foreach ($names as $i => $name) {
			$number = preg_replace('/[^0-9+]/', '', pa('r_number', $i));
			if ($number === '' || count($out) >= $MAX_RECIPIENTS) continue;
			$out[] = array(
				'order' => max(1, (int)pa('r_order', $i, 99)),
				'name' => trim($name) !== '' ? trim($name) : $number,
				'number' => $number,
				'groups' => isset($_POST['r_grp'][$i]) && is_array($_POST['r_grp'][$i]) ? array_values(array_map('trim', $_POST['r_grp'][$i])) : array(),
				'enabled' => isset($_POST['r_enabled'][$i]),
			);
		}
		usort($out, function ($a, $b) { return $a['order'] - $b['order']; });
		$cfg['recipients'] = $out;
		$gs = array();
		$gnames = isset($_POST['g_name']) && is_array($_POST['g_name']) ? $_POST['g_name'] : array();
		foreach ($gnames as $i => $gn) {
			$gn = trim(str_replace(',', ' ', $gn));
			if ($gn === '') continue;
			$gm = pa('g_min', $i, 'info');
			$gs[] = array('name' => $gn, 'min_priority' => in_array($gm, $PRIOS) ? $gm : 'info', 'can_ack' => isset($_POST['g_ack'][$i]));
		}
		$cfg['groups'] = $gs;
		$notice = save_cfg($cfgfile, $cfg) ? $L['UI.SAVED'] : $L['UI.SAVE_ERROR'];
		$form = 'recipients';
	} elseif ($action === 'alarms') {
		$builtin = array();
		$own = array();
		$ids = isset($_POST['a_id']) && is_array($_POST['a_id']) ? $_POST['a_id'] : array();
		foreach ($ids as $i => $id) {
			$id = strtolower(preg_replace('/[^A-Za-z0-9_-]/', '', $id));
			if ($id === '') continue;
			$a = alarm_from_post($i, $PRIOS);
			if (in_array($id, $BUILTIN)) { $builtin[$id] = $a; continue; }
			$a['id'] = $id;
			if ($a['name'] === '') $a['name'] = $id;
			$own[] = $a;
		}
		$cfg['builtin'] = $builtin;
		$cfg['alarms'] = $own;
		$notice = save_cfg($cfgfile, $cfg) ? $L['UI.SAVED'] : $L['UI.SAVE_ERROR'];
		$form = 'alarms';
	} elseif ($action === 'import') {
		$f = isset($_FILES['cfgfile']) ? $_FILES['cfgfile'] : null;
		$err = '';
		if (!$f || $f['error'] !== UPLOAD_ERR_OK || !is_uploaded_file($f['tmp_name'])) $err = 'IO.ERR_UPLOAD';
		elseif ($f['size'] > 1048576) $err = 'IO.ERR_SIZE';
		else $new = import_cfg(file_get_contents($f['tmp_name']), $err);
		if ($err === '') {
			// exports up to 0.4.0-beta.11 contain the PIN in plain text: store it, keep it out of the config.
			// Newer exports have no PIN: the stored PIN stays as it is.
			if (isset($new['modem']) && is_array($new['modem']) && array_key_exists('pin', $new['modem'])) {
				$ipin = clean_pin($new['modem']['pin']);
				if ($ipin !== '') pin_write($pinfile, $ipin);
				unset($new['modem']['pin']);
				if (!$new['modem']) $new['modem'] = new stdClass();
			}
			// keep the previous config next to it, in case the wrong file was imported
			if (is_file($cfgfile)) @copy($cfgfile, "$cfgfile.bak");
			if (save_cfg($cfgfile, $new)) { $cfg = load_cfg($cfgfile); $notice = $L['IO.IMPORTED']; }
			else $err = 'UI.SAVE_ERROR';
		}
		if ($err !== '') { $notice = $L[$err]; $notice_err = true; }
		$form = 'settings';
	} elseif ($action === 'testsms') {
		if (post('test_text') !== '')
			$notice = drop_job($outbox, array('reason' => 'test', 'text' => post('test_text'), 'to' => post('test_to') !== '' ? array(post('test_to')) : null)) ? $L['UI.TEST_QUEUED'] : $L['UI.SAVE_ERROR'];
		$form = 'status';
	} elseif ($action === 'simcheck') {
		$notice = drop_job($outbox, array('simcheck' => 1)) ? $L['UI.TEST_QUEUED'] : $L['UI.SAVE_ERROR'];
		$form = 'status';
	} elseif ($action === 'ack') {
		$notice = drop_job($outbox, array('ack' => post('ack_id', 'all'))) ? $L['UI.ACK_QUEUED'] : $L['UI.SAVE_ERROR'];
		$form = 'status';
	}
}

// ------------------------------------------------------------------ view data
$base = isset($cfg['mqtt']['base_topic']) ? $cfg['mqtt']['base_topic'] : 'loxguard';
$checks = isset($cfg['checks']) ? $cfg['checks'] : array();
$recipients = isset($cfg['recipients']) ? $cfg['recipients'] : array();
$groupdefs = norm_groups(isset($cfg['groups']) ? $cfg['groups'] : array('Familie'), $PRIOS);
$groups = array_map(function ($g) { return $g['name']; }, $groupdefs);
$status = json_decode(@file_get_contents($statusfile), true);
$TS = isset($TEXTS[sms_lang($cfg, $TEXTS)]) ? $TEXTS[sms_lang($cfg, $TEXTS)] : array('names' => array(), 'text' => array(), 'clear_text' => array(), 'combined' => '', 'ack_hint' => '', 'test' => 'Test');
function cv($arr, $k, $d) { return isset($arr[$k]) ? $arr[$k] : $d; }

$tabs = array('status' => 'NAV.STATUS', 'alarms' => 'NAV.ALARMS', 'recipients' => 'NAV.RECIPIENTS', 'settings' => 'NAV.SETTINGS', 'history' => 'NAV.HISTORY', 'loxone' => 'NAV.LOXONE', 'logs' => 'NAV.LOGS');
$i = 10;
foreach ($tabs as $k => $label) {
	$navbar[$i]['Name'] = $L[$label];
	$navbar[$i]['URL'] = "index.php?form=$k";
	$navbar[$i]['active'] = ($form === $k);
	$i += 10;
}

LBWeb::lbheader("LoxGuard LTE V$version", "https://github.com/holgerb007-ai/LoxBerry-Plugin-LoxGuardLTE", "", true);
echo '<div class="lb-content">';
if ($notice) echo '<div class="lb-card" style="background:' . ($notice_err ? '#fbe3e3' : '#e5f4e4') . ';padding:0.6em 1em;margin-bottom:1em">' . h($notice) . '</div>';
if ($form === 'logs') {
	echo LBWeb::loglist_html();
} else {
	$tpl = array_key_exists($form, $tabs) ? $form : 'status';
	include "$lbptemplatedir/$tpl.html";
}
?>
<dialog class="lb-modal" id="lg-confirm">
  <div class="lb-modal-header"><h2><?= h($L['UI.CONFIRM_TITLE']) ?></h2></div>
  <div class="lb-modal-content">
    <p id="lg-confirm-text"></p>
    <button class="lb-btn lb-btn-danger" type="button" id="lg-confirm-yes"><?= h($L['UI.YES_DELETE']) ?></button>
    <button class="lb-btn" type="button" onclick="document.getElementById('lg-confirm').close()"><?= h($L['UI.CANCEL']) ?></button>
  </div>
</dialog>
<script>
function lgConfirm(text, onYes, yesLabel) {
  var d = document.getElementById('lg-confirm');
  var y = document.getElementById('lg-confirm-yes');
  if (!y.dataset.label) y.dataset.label = y.textContent;
  y.textContent = yesLabel || y.dataset.label;
  document.getElementById('lg-confirm-text').textContent = text;
  document.getElementById('lg-confirm-yes').onclick = function () { d.close(); onYes(); };
  d.showModal();
}
</script>
</div>
<?php
LBWeb::lbfooter();
