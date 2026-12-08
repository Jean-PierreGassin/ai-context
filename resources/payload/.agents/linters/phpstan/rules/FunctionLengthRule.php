<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PersonalPHPStan\Support\FunctionHeader;
use PhpParser\Node;
use PhpParser\Node\FunctionLike;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FunctionLike>
 */
final class FunctionLengthRule implements Rule
{
    private const MAXIMUM_LINES = 50;

    public function getNodeType(): string
    {
        return FunctionLike::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $length = FunctionHeader::length($node);

        if ($node->getStmts() === null || $length <= self::MAXIMUM_LINES) {
            return [];
        }

        $name = FunctionHeader::name($node);

        return [
            RuleErrorBuilder::message(sprintf('Function %s has %d lines, more than %d.', $name, $length, self::MAXIMUM_LINES))
                ->line(FunctionHeader::line($node))
                ->identifier('personal.functionLength')
                ->build(),
        ];
    }
}
