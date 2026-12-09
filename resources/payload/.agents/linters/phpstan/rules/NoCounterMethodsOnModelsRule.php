<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use Illuminate\Database\Eloquent\Model;
use PhpParser\Node;
use PhpParser\Node\Expr\MethodCall;
use PhpParser\Node\Expr\Variable;
use PhpParser\Node\Identifier;
use PhpParser\Node\Stmt\ClassMethod;
use PhpParser\NodeFinder;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<ClassMethod>
 */
final class NoCounterMethodsOnModelsRule implements Rule
{
    private const array COUNTER_CALLS = ['increment', 'decrement', 'incrementQuietly', 'decrementQuietly', 'incrementEach', 'decrementEach'];

    public function getNodeType(): string
    {
        return ClassMethod::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $class = $scope->getClassReflection();

        if ($class === null || ! in_array(Model::class, $class->getParentClassesNames(), true)) {
            return [];
        }

        $method = $node->name->toString();

        if (! preg_match('/^(increment|decrement)[A-Z]/', $method) && ! $this->callsCounterOnItself($node)) {
            return [];
        }

        return [
            RuleErrorBuilder::message(sprintf(
                'Counter method %s::%s() on a model. Do the arithmetic in the Action with one update() instead.',
                $class->getDisplayName(),
                $method,
            ))->identifier('personal.modelCounterMethod')->build(),
        ];
    }

    private function callsCounterOnItself(ClassMethod $node): bool
    {
        $call = (new NodeFinder())->findFirst($node->stmts ?? [], static fn (Node $child): bool => $child instanceof MethodCall
            && $child->var instanceof Variable
            && $child->var->name === 'this'
            && $child->name instanceof Identifier
            && in_array($child->name->toString(), self::COUNTER_CALLS, true));

        return $call !== null;
    }
}
