<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
use PhpParser\Node\Stmt\Trait_;
use PhpParser\NodeFinder;
use PHPStan\Analyser\Scope;
use PHPStan\Node\FileNode;
use PHPStan\Rules\Rule;
use PHPStan\Rules\RuleErrorBuilder;

/**
 * @implements Rule<FileNode>
 */
final class AnalysedFileRule implements Rule
{
    public function getNodeType(): string
    {
        return FileNode::class;
    }

    public function processNode(Node $node, Scope $scope): array
    {
        $declaresTrait = (new NodeFinder())->findFirstInstanceOf($node->getNodes(), Trait_::class) !== null;

        if ($declaresTrait) {
            return [];
        }

        return [
            RuleErrorBuilder::message('File analysed by the personal rules.')
                ->line(1)
                ->identifier('personal.analysed')
                ->nonIgnorable()
                ->build(),
        ];
    }
}
