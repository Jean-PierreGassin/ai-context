<?php

declare(strict_types=1);

$directories = [__DIR__];
$private = getenv('AGENTS_LINTERS_PRIVATE');

if ($private) {
    $directories[] = "{$private}/phpstan";
}

foreach ($directories as $directory) {
    foreach ([...glob("{$directory}/support/*.php"), ...glob("{$directory}/rules/*.php")] as $file) {
        require_once $file;
    }
}
