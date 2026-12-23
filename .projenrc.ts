import { awscdk, javascript } from 'projen';

const constructsVersion = '10.8.1';
const project = new awscdk.AwsCdkConstructLibrary({
  author: 'Renovo Solutions',
  authorAddress: 'webmaster+cdk@renovo1.com',
  projenrcTs: true,
  packageManager: javascript.NodePackageManager.PNPM,
  cdkVersion: '2.279.0',
  cdkCliVersion: '2.1151.0',
  constructsVersion,
  projenVersion: '0.105.43',
  jsiiVersion: '6.0.27',
  typescriptVersion: '6.0.3',
  addPackageManagerToDevEngines: false,
  pnpmOptions: {
    workspaceYamlOptions: {
      minimumReleaseAgeExclude: ['@renovolive/*', '@renovosolutions/*'],
    },
  },
  tsconfig: {
    compilerOptions: {
      types: ['node', 'jest'],
    },
  },
  defaultReleaseBranch: 'master',
  majorVersion: 2,
  name: '@renovosolutions/cdk-library-certbot',
  description: 'AWS CDK Construct Library to manage Lets Encrypt certificate renewals with Certbot',
  repositoryUrl: 'https://github.com/RenovoSolutions/cdk-library-certbot.git',
  deps: [
    '@renovosolutions/cdk-library-one-time-event@2.1.126',
  ],
  keywords: [
    'letsencrypt',
    'certbot',
    'cdk',
    'aws-cdk',
    'aws-cdk-construct',
    'projen',
  ],
  buildWorkflow: false,
  depsUpgrade: true,
  depsUpgradeOptions: {
    workflow: false,
    exclude: ['projen'],
    workflowOptions: {
      schedule: javascript.UpgradeDependenciesSchedule.WEEKLY,
    },
  },
  githubOptions: {
    mergify: false,
    pullRequestLintOptions: {
      semanticTitle: false,
    },
  },
  stale: false,
  releaseWorkflowSetupSteps: [
    { uses: 'actions/setup-python@v6', with: { 'python-version': '3.14' } },
    { uses: 'astral-sh/setup-uv@v10.4.2', with: { version: '0.10.7' } },
  ],
  releaseToNpm: true,
  release: true,
  npmAccess: javascript.NpmAccess.PUBLIC,
  docgen: true,
  eslint: true,
  publishToPypi: {
    distName: 'renovosolutions.aws-cdk-certbot',
    module: 'renovosolutions_certbot',
  },
  jestOptions: {
    jestConfig: {
      coverageThreshold: {
        branches: 100,
        statements: 100,
        functions: 100,
        lines: 100,
      },
      fakeTimers: {
        enableGlobally: true,
      },
    },
  },
  tsconfigDev: {
    compilerOptions: {
      isolatedModules: true,
      sourceMap: false,
    },
  },
});

project.addDevDeps(
  '@jest/globals@30.2.0',
  '@stylistic/eslint-plugin@2.13.0',
  '@types/jest@30.0.0',
  '@types/node@26.6.11',
  '@typescript-eslint/eslint-plugin@8.76.0',
  '@typescript-eslint/parser@8.76.0',
  'commit-and-tag-version@13.6.0',
  'eslint@9.39.5',
  'eslint-import-resolver-typescript@4.4.5',
  'eslint-plugin-import@2.32.0',
  'jest@30.5.0',
  'jest-junit@17.0.0',
  'jsii-diff@1.143.0',
  'jsii-docgen@10.13.8',
  'jsii-pacmak@1.143.0',
  'ts-jest@29.4.15',
  'ts-node@10.9.2',
);

new javascript.UpgradeDependencies(project, {
  include: ['projen'],
  taskName: 'upgrade-projen',
  workflow: false,
  workflowOptions: {
    schedule: javascript.UpgradeDependenciesSchedule.WEEKLY,
  },
});

const ignorePatterns = [
  '.functionbundle/*',
  '**/.venv/**',
  '**/__pycache__/**',
  '**/.pytest_cache/**',
];
ignorePatterns.forEach( (pattern) => {
  project.gitignore.addPatterns(pattern);
  project.npmignore?.addPatterns(pattern);
});

// Ignore the release workflow file so it's not committed to git
project.gitignore.exclude('!/.github/workflows/release.yml');
project.gitignore.addPatterns('.github/workflows/release.yml');

project.eslint?.addRules({
  '@typescript-eslint/no-unused-vars': ['error', {
    argsIgnorePattern: '^_',
    varsIgnorePattern: '^_',
    caughtErrorsIgnorePattern: '^_',
  }],
});

project.package.file.addDeletionOverride('packageManager');
project.testTask.env('CDK_VALIDATION', 'false');

project.npmignore?.addPatterns('/function/tests/', '/.pylintrc', '/pnpm-workspace.yaml');
const lambdaTestTask = project.addTask('test:lambda', {
  description: 'Run the Lambda tests with locked Python dependencies',
  exec: 'uv lock --directory function --check && uv run --directory function --locked --group test pytest',
  // Keep the venv out of function/, which is mounted into the bundling container
  // where uv warns that the host interpreter is missing.
  env: { UV_PROJECT_ENVIRONMENT: '../.venv' },
});
project.testTask.spawn(lambdaTestTask);

project.synth();
