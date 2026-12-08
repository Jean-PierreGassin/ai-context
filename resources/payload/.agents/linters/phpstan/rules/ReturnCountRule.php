<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PersonalPHPStan\Support\FunctionHeader;
use PhpParser\Node;
use PhpParser\Node\FunctionLike;
use PhpParser\Node\Stmt\Return_;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FunctionLike>
 */
final class ReturnCountRule implements Rule
{
    private const MAXIMUM_RETURNS = 3;

    public function getNodeType(): string
    {
        return FunctionLike::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $returns = $this->returnCount($node->getStmts() ?? []);

        if ($returns <= self::MAXIMUM_RETURNS) {
            return [];
        }

        $name = FunctionHeader::name($node);
        $length = FunctionHeader::length($node);

        return [
            RuleErrorBuilder::message(sprintf('Function %s has %d returns, more than %d, across its %d lines.', $name, $returns, self::MAXIMUM_RETURNS, $length))
                ->line(FunctionHeader::line($node))
                ->identifier('personal.returnCount')
                ->build(),
        ];
    }

    /**
     * @param array<Node> $nodes
     */
    private function returnCount(array $nodes): int
    {
        $count = 0;

        foreach ($nodes as $child) {
            if ($child instanceof FunctionLike) {
                continue;
            }

            $count += (int) ($child instanceof Return_) + $this->returnCount(FunctionHeader::children($child));
        }

        return $count;
    }
}
