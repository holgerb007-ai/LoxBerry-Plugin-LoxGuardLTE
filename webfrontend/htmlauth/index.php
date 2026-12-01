<?php
require_once "loxberry_system.php";
require_once "loxberry_web.php";

$version = LBSystem::pluginversion();
$L = LBSystem::readlanguage("language.ini");
$form = isset($_REQUEST['form']) ? $_REQUEST['form'] : 'main';

$navbar[10]['Name'] = $L['NAV.STATUS'];
$navbar[10]['URL'] = 'index.php?form=main';
$navbar[10]['active'] = ($form === 'main');
$navbar[90]['Name'] = $L['NAV.LOGS'];
$navbar[90]['URL'] = 'index.php?form=logs';
$navbar[90]['active'] = ($form === 'logs');

// true = LoxBerry 4 Design System, no jQuery Mobile
LBWeb::lbheader("LoxGuard LTE V$version", "https://github.com/holgerb007-ai/LoxBerry-Plugin-LoxGuardLTE", "", true);

if ($form === 'logs') {
	echo LBWeb::loglist_html();
} else {
	$modem = shell_exec("sudo /usr/bin/mmcli -L 2>&1");
	include "$lbptemplatedir/index.html";
}

LBWeb::lbfooter();
