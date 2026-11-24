import type { components } from './schema'

export type Project = components['schemas']['ProjectRead']
export type ProjectListItem = components['schemas']['ProjectListItem']
export type ProjectList = components['schemas']['ProjectList']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectUpdate = components['schemas']['ProjectUpdate']

export type StoryNode = components['schemas']['NodeRead']
export type StoryTree = components['schemas']['StoryTreeRead']
export type NodeCreate = components['schemas']['NodeCreate']
export type NodeUpdate = components['schemas']['NodeUpdate']
export type SelectNodeResult = components['schemas']['SelectNodeResult']
export type CandidateGenerate = components['schemas']['CandidateGenerateRequest']
export type CandidateList = components['schemas']['CandidateListRead']