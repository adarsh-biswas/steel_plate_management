# plates/models.py
from django.db import models
from django.utils import timezone
import re

class SteelPlate(models.Model):
    child_plate_no = models.CharField(max_length=50, primary_key=True, db_column='CHILD_PLATE_NO')
    child_plate_thk = models.DecimalField(max_digits=10, decimal_places=2, db_column='CHILD_PLATE_THK')
    child_plate_wth = models.DecimalField(max_digits=10, decimal_places=2, db_column='CHILD_PLATE_WTH')
    child_plate_lth = models.DecimalField(max_digits=10, decimal_places=2, db_column='CHILD_PLATE_LTH')
    yd_loc_cd = models.CharField(max_length=20, db_column='YD_LOC_CD')
    spec_cd = models.CharField(max_length=50, db_column='SPEC_CD')
    cur_track_update_dtm = models.CharField(max_length=20, db_column='CUR_TRACK_UPDATE_DTM')
    dest_cd = models.CharField(max_length=10, db_column='DEST_CD')
    layer_in_piler = models.IntegerField(db_column='LAYER_IN_PILER')

    class Meta:
        db_table = 'steel_plates'
        ordering = ['layer_in_piler', 'child_plate_no']
        # Add constraint to ensure unique layers per location
        constraints = [
            models.UniqueConstraint(
                fields=['yd_loc_cd', 'layer_in_piler'],
                name='unique_layer_per_location'
            )
        ]

    def __str__(self):
        return f"{self.child_plate_no} - {self.yd_loc_cd} (Layer {self.layer_in_piler})"

    def save(self, *args, **kwargs):
        if not self.cur_track_update_dtm:
            self.cur_track_update_dtm = timezone.now().strftime('%Y%m%d%H%M%S')
        super().save(*args, **kwargs)

    @classmethod
    def get_location_components(cls):
        """Get all unique location components for dropdowns"""
        locations = cls.objects.values_list('yd_loc_cd', flat=True).distinct()
        
        odd_numbers = set()
        suffixes = set()
        
        for location in locations:
            # Parse location format: GH + 3-digit number + suffix
            match = re.match(r'^GH(\d{3})([A-Z]\d)$', location)
            if match:
                number, suffix = match.groups()
                if int(number) % 2 == 1:  # Only odd numbers
                    odd_numbers.add(int(number))
                    suffixes.add(suffix)
        
        return {
            'odd_numbers': sorted(odd_numbers),
            'suffixes': sorted(suffixes)
        }

    @classmethod
    def get_available_odd_numbers(cls):
        """Get all odd numbers from 055 to 179"""
        return list(range(55, 180, 2))

    @classmethod
    def get_available_suffixes(cls):
        """Get all available suffixes"""
        return ['G1', 'G2', 'G3', 'H1', 'H2', 'H3', 'H4']

    @classmethod
    def build_location_code(cls, odd_number, suffix):
        """Build location code from components"""
        return f"GH{odd_number:03d}{suffix}"

    @classmethod
    def parse_location_code(cls, location_code):
        """Parse location code into components"""
        match = re.match(r'^GH(\d{3})([A-Z]\d)$', location_code.upper())
        if match:
            number, suffix = match.groups()
            return int(number), suffix
        return None, None

    @classmethod
    def get_plates_by_location(cls, location):
        """Get all plates in a specific location ordered by layer (highest first - top of stack)"""
        return cls.objects.filter(yd_loc_cd=location).order_by('-layer_in_piler')

    @classmethod
    def get_next_layer(cls, location):
        """Get the next available layer number for a location"""
        max_layer = cls.objects.filter(yd_loc_cd=location).aggregate(
            models.Max('layer_in_piler')
        )['layer_in_piler__max']
        return (max_layer or 0) + 1

    @classmethod
    def get_next_layers(cls, location, count):
        """Get the next N available layer numbers for a location"""
        max_layer = cls.objects.filter(yd_loc_cd=location).aggregate(
            models.Max('layer_in_piler')
        )['layer_in_piler__max'] or 0
        
        return list(range(max_layer + 1, max_layer + 1 + count))

    @classmethod
    def location_exists(cls, location):
        """Check if a location has any plates"""
        return cls.objects.filter(yd_loc_cd=location).exists()

    @classmethod
    def get_location_stats(cls, location):
        """Get statistics for a location"""
        plates = cls.objects.filter(yd_loc_cd=location)
        if not plates.exists():
            return {
                'total_plates': 0,
                'min_layer': 0,
                'max_layer': 0,
                'layers_used': []
            }
        
        stats = plates.aggregate(
            total_plates=models.Count('child_plate_no'),
            min_layer=models.Min('layer_in_piler'),
            max_layer=models.Max('layer_in_piler')
        )
        
        layers_used = list(plates.values_list('layer_in_piler', flat=True).order_by('layer_in_piler'))
        
        return {
            'total_plates': stats['total_plates'],
            'min_layer': stats['min_layer'],
            'max_layer': stats['max_layer'],
            'layers_used': layers_used
        }

    def move_to_location(self, new_location):
        """Move plate to a new location"""
        if self.yd_loc_cd == new_location:
            raise ValueError("Plate is already in the specified location")
        
        old_location = self.yd_loc_cd
        old_layer = self.layer_in_piler
        
        # Get next available layer at destination
        new_layer = self.get_next_layer(new_location)
        
        # Update plate location and layer
        self.yd_loc_cd = new_location
        self.layer_in_piler = new_layer
        self.cur_track_update_dtm = timezone.now().strftime('%Y%m%d%H%M%S')
        self.save()
        
        # Reorganize layers at the old location (close gaps)
        self._reorganize_layers_after_removal(old_location, old_layer)
        
        return {
            'old_location': old_location,
            'old_layer': old_layer,
            'new_location': new_location,
            'new_layer': new_layer
        }

    @classmethod
    def _reorganize_layers_after_removal(cls, location, removed_layer):
        """Reorganize layers after a plate is removed to close gaps"""
        # Get all plates in the location that were above the removed layer
        plates_to_reorganize = cls.objects.filter(
            yd_loc_cd=location,
            layer_in_piler__gt=removed_layer
        ).order_by('layer_in_piler')
        
        # Move each plate down by one layer
        for plate in plates_to_reorganize:
            plate.layer_in_piler -= 1
            plate.cur_track_update_dtm = timezone.now().strftime('%Y%m%d%H%M%S')
            plate.save()

    @classmethod
    def bulk_move_plates(cls, plate_numbers, from_location, to_location):
        """Move multiple plates from one location to another"""
        if from_location == to_location:
            raise ValueError("Source and destination locations cannot be the same")
        
        # Get plates to move
        plates_to_move = cls.objects.filter(
            child_plate_no__in=plate_numbers,
            yd_loc_cd=from_location
        ).order_by('layer_in_piler')
        
        if not plates_to_move.exists():
            raise ValueError("No plates found in the specified location")
        
        # Validate all plates are in the source location
        found_plates = set(plates_to_move.values_list('child_plate_no', flat=True))
        missing_plates = set(plate_numbers) - found_plates
        if missing_plates:
            raise ValueError(f"Plates not found in {from_location}: {', '.join(missing_plates)}")
        
        # Get next available layers at destination
        next_layers = cls.get_next_layers(to_location, len(plates_to_move))
        
        # Track old positions for layer reorganization
        old_layers = list(plates_to_move.values_list('layer_in_piler', flat=True))
        
        # Move plates to new location
        moved_plates = []
        for i, plate in enumerate(plates_to_move):
            old_location = plate.yd_loc_cd
            old_layer = plate.layer_in_piler
            
            plate.yd_loc_cd = to_location
            plate.layer_in_piler = next_layers[i]
            plate.cur_track_update_dtm = timezone.now().strftime('%Y%m%d%H%M%S')
            plate.save()
            
            moved_plates.append({
                'plate_no': plate.child_plate_no,
                'old_location': old_location,
                'old_layer': old_layer,
                'new_location': to_location,
                'new_layer': next_layers[i]
            })
        
        # Reorganize layers at source location
        cls._reorganize_bulk_layers_after_removal(from_location, old_layers)
        
        return moved_plates

    @classmethod
    def _reorganize_bulk_layers_after_removal(cls, location, removed_layers):
        """Reorganize layers after multiple plates are removed"""
        # Sort removed layers in ascending order
        removed_layers_sorted = sorted(removed_layers)
        
        # Get all remaining plates in the location
        remaining_plates = cls.objects.filter(yd_loc_cd=location).order_by('layer_in_piler')
        
        # Reassign layers sequentially starting from 1
        new_layer = 1
        for plate in remaining_plates:
            if plate.layer_in_piler != new_layer:
                plate.layer_in_piler = new_layer
                plate.cur_track_update_dtm = timezone.now().strftime('%Y%m%d%H%M%S')
                plate.save()
            new_layer += 1