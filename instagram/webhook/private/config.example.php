<?php
// Copy to config.php only in the private directory on the hosting server.
// Prefer the server secret store. Do not copy tokens to public files, chat, logs or Git.
return [
    'account_id' => getenv('JUPITER_INSTAGRAM_ID') ?: '',
    'app_secret' => getenv('JUPITER_META_APP_SECRET') ?: '',
    'verify_token' => getenv('JUPITER_VERIFY_TOKEN') ?: '',
    'actions_token' => getenv('JUPITER_DISPATCH_TOKEN') ?: '',
];
