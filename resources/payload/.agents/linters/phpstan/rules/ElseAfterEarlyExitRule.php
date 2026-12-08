<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Expr\Exit_;
use PhpParser\Node\Expr\Throw_;
use PhpParser\Node\Stmt;
use PhpParser\Node\Stmt\Break_;
use PhpParser\Node\Stmt\Continue_;
use PhpParser\Node\Stmt\ElseIf_;
use PhpParser\Node\Stmt\Expression;
use PhpParser\Node\Stmt\If_;
use PhpParser\Node\Stmt\Return_;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<If_>
 */
final class ElseAfterEarlyExitRule implements Rule
{
    public function getNodeType(): string
    {
        return If_::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $branches = [$node->stmts, ...array_map(static fn (ElseIf_ $elseIf): array => $elseIf->stmts, $node->elseifs)];
        $followers = array_values(array_filter([...$node->elseifs, $node->else]));
        $errors = [];

        foreach ($followers as $index => $follower) {
            if (! $this->exits($branches[$index])) {
                break;
            }

            $errors[] = RuleErrorBuilder::message('Unnecessary else after an early exit.')
                ->line($follower->getStartLine())
                ->identifier('personal.elseAfterExit')
                ->build();
        }

        return $errors;
    }

    /**
     * @param array<Stmt> $statements
     */
    private function exits(array $statements): bool
    {
        $last = end($statements);

        if ($last instanceof Return_ || $last instanceof Continue_ || $last instanceof Break_) {
            return true;
        }

        return $last instanceof Expression && ($last->expr instanceof Throw_ || $last->expr instanceof Exit_);
    }
}
