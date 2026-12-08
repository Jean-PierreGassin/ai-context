<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PersonalPHPStan\Support\FunctionHeader;
use PhpParser\Node;
use PhpParser\Node\Expr\Match_;
use PhpParser\Node\Stmt\Do_;
use PhpParser\Node\Stmt\For_;
use PhpParser\Node\Stmt\Foreach_;
use PhpParser\Node\Stmt\If_;
use PhpParser\Node\Stmt\Switch_;
use PhpParser\Node\Stmt\TryCatch;
use PhpParser\Node\Stmt\While_;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Rules\IdentifierRuleError;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FileNode>
 */
final class ControlNestingRule implements Rule
{
    private const MAXIMUM_DEPTH = 3;

    private const CONTROL_NODES = [
        If_::class,
        For_::class,
        Foreach_::class,
        While_::class,
        Do_::class,
        Switch_::class,
        TryCatch::class,
        Match_::class,
    ];

    public function getNodeType(): string
    {
        return FileNode::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        return $this->nestingErrors($node->getNodes(), 0);
    }

    /**
     * @param array<Node> $nodes
     * @return list<IdentifierRuleError>
     */
    private function nestingErrors(array $nodes, int $depth): array
    {
        $errors = [];

        foreach ($nodes as $child) {
            $childDepth = $depth + (int) $this->isControl($child);

            if ($childDepth > $depth && $childDepth > self::MAXIMUM_DEPTH) {
                $errors[] = RuleErrorBuilder::message(sprintf('Control structure nested %d levels deep, more than %d.', $childDepth, self::MAXIMUM_DEPTH))
                    ->line($child->getStartLine())
                    ->identifier('personal.controlNesting')
                    ->build();
            }

            array_push($errors, ...$this->nestingErrors(FunctionHeader::children($child), $childDepth));
        }

        return $errors;
    }

    private function isControl(Node $node): bool
    {
        foreach (self::CONTROL_NODES as $controlNode) {
            if ($node instanceof $controlNode) {
                return true;
            }
        }

        return false;
    }
}
