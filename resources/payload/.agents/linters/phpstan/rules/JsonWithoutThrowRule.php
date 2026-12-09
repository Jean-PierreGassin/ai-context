<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Expr\ConstFetch;
use PhpParser\Node\Expr\FuncCall;
use PhpParser\Node\Name;
use PhpParser\NodeFinder;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FuncCall>
 */
final class JsonWithoutThrowRule implements Rule
{
    private const JSON_FUNCTIONS = ['json_decode', 'json_encode'];

    private const THROW_FLAG = 'JSON_THROW_ON_ERROR';

    public function getNodeType(): string
    {
        return FuncCall::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $name = $node->name;

        if (! $name instanceof Name || $node->isFirstClassCallable()) {
            return [];
        }

        $function = strtolower($name->getLast());

        if (! in_array($function, self::JSON_FUNCTIONS, true) || $this->throwsOnError($node)) {
            return [];
        }

        return [
            RuleErrorBuilder::message(sprintf('%s() without %s.', $function, self::THROW_FLAG))
                ->identifier('personal.jsonWithoutThrow')
                ->build(),
        ];
    }

    private function throwsOnError(FuncCall $call): bool
    {
        $finder = new NodeFinder();

        foreach ($call->getArgs() as $argument) {
            if ($argument->unpack || $finder->findFirst($argument, $this->isThrowFlag(...)) !== null) {
                return true;
            }
        }

        return false;
    }

    private function isThrowFlag(Node $node): bool
    {
        if (! $node instanceof ConstFetch) {
            return false;
        }

        $name = $node->name;

        return $name->getLast() === self::THROW_FLAG;
    }
}
