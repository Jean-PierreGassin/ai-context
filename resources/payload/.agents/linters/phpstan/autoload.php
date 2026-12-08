<?php

declare(strict_types=1);

foreach ([...glob(__DIR__.'/support/*.php'), ...glob(__DIR__.'/rules/*.php')] as $file) {
    require_once $file;
}
