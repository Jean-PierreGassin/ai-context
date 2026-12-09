<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Expr\Ternary;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<Ternary>
 */
final class TernaryRule implements Rule
{
    public function getNodeType(): string
    {
        return Ternary::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $branch = $node->if ?? $node->else;

        return [
            RuleErrorBuilder::message('Ternary operator.')
                ->line($branch->getStartLine())
                ->identifier('personal.ternary')
                ->build(),
        ];
    }
}
