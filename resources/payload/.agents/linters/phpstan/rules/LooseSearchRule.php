<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Arg;
use PhpParser\Node\Expr\ConstFetch;
use PhpParser\Node\Expr\FuncCall;
use PhpParser\Node\Name;
use PHPStan\Analyser\Scope;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FuncCall>
 */
final class LooseSearchRule implements Rule
{
    private const SEARCH_FUNCTIONS = ['in_array', 'array_search'];

    private const STRICT_POSITION = 2;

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

        if (! in_array($function, self::SEARCH_FUNCTIONS, true) || $this->isStrict($node->getArgs())) {
            return [];
        }

        return [
            RuleErrorBuilder::message(sprintf('%s() without strict: true.', $function))
                ->identifier('personal.looseSearch')
                ->build(),
        ];
    }

    /**
     * @param array<Arg> $arguments
     */
    private function isStrict(array $arguments): bool
    {
        foreach ($arguments as $position => $argument) {
            if ($argument->unpack || ($this->isStrictArgument($argument, $position) && $this->isTrue($argument))) {
                return true;
            }
        }

        return false;
    }

    private function isStrictArgument(Arg $argument, int $position): bool
    {
        $name = $argument->name;

        return $name?->toString() === 'strict' || ($name === null && $position === self::STRICT_POSITION);
    }

    private function isTrue(Arg $argument): bool
    {
        $constant = $argument->value;

        if (! $constant instanceof ConstFetch) {
            return false;
        }

        $name = $constant->name;

        return $name->toLowerString() === 'true';
    }
}
