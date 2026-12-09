<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use Illuminate\Database\Eloquent\Model;
use PhpParser\Node;
use PHPStan\Analyser\Scope;
use PHPStan\Node\InClassNode;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<InClassNode>
 */
final class FinalModelRule implements Rule
{
    public function getNodeType(): string
    {
        return InClassNode::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $class = $node->getClassReflection();

        if (! $class->isFinalByKeyword() || ! in_array(Model::class, $class->getParentClassesNames(), true)) {
            return [];
        }

        $declaration = $node->getOriginalNode();
        $name = $declaration->name ?? $declaration;

        return [
            RuleErrorBuilder::message(sprintf('Eloquent model %s is final.', $class->getDisplayName()))
                ->line($name->getStartLine())
                ->identifier('personal.finalModel')
                ->build(),
        ];
    }
}
