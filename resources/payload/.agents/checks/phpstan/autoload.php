<?php

declare(strict_types=1);

foreach (glob(__DIR__.'/rules/*.php') as $rule) {
    require_once $rule;
}
