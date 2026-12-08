<?php

declare(strict_types=1);

namespace PersonalPHPStan\Rules;

use PhpParser\Node;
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
        return [
            RuleErrorBuilder::message('File analysed by the personal rules.')
                ->line(1)
                ->identifier('personal.analysed')
                ->nonIgnorable()
                ->build(),
        ];
    }
}
