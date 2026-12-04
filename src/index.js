import help from '../help.md';
import demo from '../examples/notification.md';
import { createWorker } from './bot.js';
import { createUserBot } from './session.js';

export const UserBot = createUserBot({ help, demo });
export default createWorker();
