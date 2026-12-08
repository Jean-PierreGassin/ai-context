<?php

declare(strict_types=1);

namespace PersonalPHPStan\Support;

use PhpParser\Node;
use PhpParser\Node\FunctionLike;
use PhpParser\Node\Identifier;
use PhpParser\Node\Stmt\ClassMethod;
use PhpParser\Node\Stmt\Function_;

final class FunctionHeader
{
    public static function line(FunctionLike $function): int
    {
        $name = self::identifier($function);

        return $name?->getStartLine() ?? $function->getStartLine();
    }

    public static function name(FunctionLike $function): string
    {
        $name = self::identifier($function);

        if ($name === null) {
            return 'closure';
        }

        return "{$name}()";
    }

    public static function length(FunctionLike $function): int
    {
        return $function->getEndLine() - self::line($function) + 1;
    }

    /**
     * @return list<Node>
     */
    public static function children(Node $node): array
    {
        $children = [];

        foreach ($node->getSubNodeNames() as $name) {
            $subNodes = $node->{$name};

            if (! is_array($subNodes)) {
                $subNodes = [$subNodes];
            }

            foreach ($subNodes as $child) {
                if ($child instanceof Node) {
                    $children[] = $child;
                }
            }
        }

        return $children;
    }

    private static function identifier(FunctionLike $function): ?Identifier
    {
        if ($function instanceof ClassMethod || $function instanceof Function_) {
            return $function->name;
        }

        return null;
    }
}
