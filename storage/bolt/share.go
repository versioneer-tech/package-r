package bolt

import (
	"errors"

	"github.com/asdine/storm/v3"

	appErrors "github.com/versioneer-tech/package-r/errors"
	"github.com/versioneer-tech/package-r/share"
)

type shareBackend struct {
	db *storm.DB
}

func (s shareBackend) All() ([]*share.Link, error) {
	var v []*share.Link
	err := s.db.All(&v)
	if errors.Is(err, storm.ErrNotFound) {
		return v, appErrors.ErrNotExist
	}

	return v, err
}

func (s shareBackend) GetByHash(hash string) (*share.Link, error) {
	var v share.Link
	err := s.db.One("Hash", hash, &v)
	if errors.Is(err, storm.ErrNotFound) {
		return nil, appErrors.ErrNotExist
	}

	return &v, err
}

func (s shareBackend) Save(l *share.Link) error {
	err := s.db.Save(l)
	if errors.Is(err, storm.ErrAlreadyExists) {
		return appErrors.ErrExist
	}
	return err
}

func (s shareBackend) Update(l *share.Link) error {
	tx, err := s.db.Begin(true)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	var existing share.Link
	err = tx.One("Hash", l.Hash, &existing)
	if errors.Is(err, storm.ErrNotFound) {
		return appErrors.ErrNotExist
	}
	if err != nil {
		return err
	}
	// Storm Update skips zero values, but share settings replace the record.
	if err := tx.Save(l); err != nil {
		return err
	}
	return tx.Commit()
}
