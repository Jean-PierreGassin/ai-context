<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PersonalPHPStan\Support\FunctionHeader;
use PhpParser\Node;
use PhpParser\Node\Arg;
use PhpParser\Node\ArrayItem;
use PhpParser\Node\Const_;
use PhpParser\Node\DeclareItem;
use PhpParser\Node\Expr\Array_;
use PhpParser\Node\Expr\Assign;
use PhpParser\Node\Expr\AssignOp;
use PhpParser\Node\Expr\AssignRef;
use PhpParser\Node\Expr\UnaryMinus;
use PhpParser\Node\Expr\UnaryPlus;
use PhpParser\Node\MatchArm;
use PhpParser\Node\Param;
use PhpParser\Node\PropertyItem;
use PhpParser\Node\Scalar\Float_;
use PhpParser\Node\Scalar\Int_;
use PhpParser\Node\StaticVar;
use PhpParser\Node\Stmt\Case_;
use PhpParser\Node\Stmt\EnumCase;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Rules\IdentifierRuleError;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FileNode>
 */
final class UnnamedLiteralRule implements Rule
{
    private const SMALL_LITERALS = ['0', '1', '2'];

    private const EXEMPT_PATH = '~(^|/)(tests?|__tests__|spec|specs|config|migrations|database|fixtures|seeders|factories)/|Test\.php$|\.config\.\w+$~';

    private const NAMING_PARENTS = [
        Assign::class,
        AssignOp::class,
        AssignRef::class,
        Const_::class,
        DeclareItem::class,
        Param::class,
        PropertyItem::class,
        StaticVar::class,
        EnumCase::class,
        Case_::class,
        MatchArm::class,
    ];

    public function getNodeType(): string
    {
        return FileNode::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        if (preg_match(self::EXEMPT_PATH, $scope->getFile()) === 1) {
            return [];
        }

        return $this->literalErrors($node->getNodes(), []);
    }

    /**
     * @param array<Node> $nodes
     * @param list<Node> $ancestors
     * @return list<IdentifierRuleError>
     */
    private function literalErrors(array $nodes, array $ancestors): array
    {
        $errors = [];

        foreach ($nodes as $child) {
            if (($child instanceof Int_ || $child instanceof Float_) && ! $this->isNamed($child, $ancestors)) {
                $errors[] = RuleErrorBuilder::message(sprintf('Unnamed literal %s.', $this->raw($child)))
                    ->line($child->getStartLine())
                    ->identifier('personal.unnamedLiteral')
                    ->build();
            }

            array_push($errors, ...$this->literalErrors(FunctionHeader::children($child), [...$ancestors, $child]));
        }

        return $errors;
    }

    /**
     * @param list<Node> $ancestors
     */
    private function isNamed(Int_|Float_ $literal, array $ancestors): bool
    {
        $parents = array_reverse($ancestors);

        while ($parents !== [] && ($parents[0] instanceof UnaryMinus || $parents[0] instanceof UnaryPlus)) {
            array_shift($parents);
        }

        $parent = $parents[0] ?? null;
        $isNamedArgument = $parent instanceof Arg && $parent->name !== null;
        $isArrayData = $parent instanceof ArrayItem && ($parent->key !== null || $this->isDataRow($parents[1] ?? null));
        $isSmall = in_array($this->raw($literal), self::SMALL_LITERALS, true);

        return $isSmall || $isNamedArgument || $isArrayData || $this->isNamingParent($parent);
    }

    private function isNamingParent(?Node $parent): bool
    {
        foreach (self::NAMING_PARENTS as $namingParent) {
            if ($parent instanceof $namingParent) {
                return true;
            }
        }

        return false;
    }

    private function isDataRow(?Node $array): bool
    {
        if (! $array instanceof Array_) {
            return false;
        }

        foreach ($array->items as $item) {
            $isNumber = $item->value instanceof Int_ || $item->value instanceof Float_;

            if ($item->key !== null || ! $isNumber) {
                return false;
            }
        }

        return true;
    }

    private function raw(Int_|Float_ $literal): string
    {
        return (string) $literal->getAttribute('rawValue', $literal->value);
    }
}
