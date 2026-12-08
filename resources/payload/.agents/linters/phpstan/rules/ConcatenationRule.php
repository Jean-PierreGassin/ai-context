<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Expr\ArrayDimFetch;
use PhpParser\Node\Expr\BinaryOp\Concat;
use PhpParser\Node\Expr\MethodCall;
use PhpParser\Node\Expr\NullsafeMethodCall;
use PhpParser\Node\Expr\NullsafePropertyFetch;
use PhpParser\Node\Expr\PropertyFetch;
use PhpParser\Node\Expr\StaticPropertyFetch;
use PhpParser\Node\Expr\Variable;
use PhpParser\Node\Scalar\InterpolatedString;
use PhpParser\Node\Scalar\String_;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<Concat>
 */
final class ConcatenationRule implements Rule
{
    private const VARIABLE_NODES = [
        Variable::class,
        PropertyFetch::class,
        NullsafePropertyFetch::class,
        StaticPropertyFetch::class,
        ArrayDimFetch::class,
    ];

    public function getNodeType(): string
    {
        return Concat::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $joinsVariable = ($this->isString($node->left) && $this->isVariable($node->right))
            || ($this->isVariable($node->left) && $this->isString($node->right));

        if (! $joinsVariable) {
            return [];
        }

        return [
            RuleErrorBuilder::message('String concatenated with a variable.')
                ->identifier('personal.concatenation')
                ->build(),
        ];
    }

    private function isString(Expr $expression): bool
    {
        return $expression instanceof String_ || $expression instanceof InterpolatedString;
    }

    private function isVariable(Expr $expression): bool
    {
        $receiver = $expression;

        while ($receiver instanceof MethodCall || $receiver instanceof NullsafeMethodCall) {
            $receiver = $receiver->var;
        }

        foreach (self::VARIABLE_NODES as $variableNode) {
            if ($receiver instanceof $variableNode) {
                return true;
            }
        }

        return false;
    }
}
