import cors from 'cors';
import dotenv from 'dotenv';
import express from 'express';
import { randomUUID } from 'crypto';
import fs from 'fs';
import path from 'path';
import { pool } from './db.js';
import multer from 'multer';

dotenv.config();

import { CarsController, UserController } from './controllers/index.js';
import { checkAuth, handleValidationErrors } from './utils/index.js';
import { getVersion } from './utils/version.js';
import {
    createCarValidation,
    loginValidation,
    registerValidation,
} from './validations.js';

const app = express();

app.use(cors());

app.get('/health', async (_, res) => {
    try {
        await pool.query('SELECT 1');
        res.json({ status: 'ok' });
    } catch {
        res.status(503).json({ status: 'unavailable' });
    }
});

app.get('/version', (_, res) => {
    res.json(getVersion());
});

const storage = multer.diskStorage({
    destination: (_, __, cb) => {
        if (!fs.existsSync('uploads')) {
            fs.mkdirSync('uploads');
        }
        cb(null, 'uploads');
    },
    filename: (_, file, cb) => {
        cb(null, `${randomUUID()}${path.extname(file.originalname).toLowerCase()}`);
    },
});

const upload = multer({ storage });

app.use(express.json());
// Uploaded names are random UUIDs, so a file's content never changes.
app.use('/uploads', express.static('uploads', { maxAge: '1y', immutable: true }));

app.post(
    '/auth/login',
    loginValidation,
    handleValidationErrors,
    UserController.login
);
app.post(
    '/auth/register',
    registerValidation,
    handleValidationErrors,
    UserController.register
);
app.get('/auth/me', checkAuth, UserController.getUser);

app.post('/upload', checkAuth, upload.single('image'), (req, res) => {
    res.json({
        url: `uploads/${req.file.filename}`,
    });
});

app.get('/cars', CarsController.getAll);
app.get('/cars/:id', CarsController.getOne);
app.post(
    '/cars',
    checkAuth,
    createCarValidation,
    handleValidationErrors,
    CarsController.setCar
);
app.delete('/cars/:id', checkAuth, CarsController.deleteCar);
app.patch(
    '/cars/:id',
    checkAuth,
    handleValidationErrors,
    CarsController.updateCar
);

const PORT = process.env.PORT || 5000;

if (process.env.NODE_ENV !== 'test') app.listen(PORT, (err) => {
    if (err) {
        return console.log(err);
    }

    console.log('Server is listening on port 5000');
});

export default app;
